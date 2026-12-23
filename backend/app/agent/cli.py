import argparse
import asyncio
import sys
from uuid import UUID, uuid4

from langchain_core.messages import HumanMessage
from langchain_groq import ChatGroq
from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from sqlalchemy import select
from sqlalchemy.engine import make_url
from langgraph.types import Command

from app.agent.graph import build_graph, graph_run_config
from app.config import settings
from app.db import SessionLocal
from app.models import User


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Chat with the demo customer support agent.")
    parser.add_argument("--user-id", required=True, type=UUID, help="Seeded demo user's UUID")
    parser.add_argument(
        "--thread-id",
        default=None,
        help="Resume this checkpointed conversation (defaults to a new UUID)",
    )
    return parser


def _require_model_settings() -> ChatGroq:
    if settings.groq_api_key is None or not settings.groq_api_key.get_secret_value().strip():
        raise RuntimeError("Set GROQ_API_KEY in backend/.env before starting the agent CLI.")
    return ChatGroq(
        model=settings.llm_model,
        temperature=0,
        api_key=settings.groq_api_key.get_secret_value(),
    )


def _langfuse_setup() -> tuple[list[CallbackHandler], Langfuse | None]:
    public_key = settings.langfuse_public_key
    secret_key = settings.langfuse_secret_key
    if not public_key or secret_key is None or not secret_key.get_secret_value():
        print("Langfuse credentials are absent; tracing is disabled for this run.", file=sys.stderr)
        return [], None

    client = Langfuse(
        public_key=public_key,
        secret_key=secret_key.get_secret_value(),
        host=settings.langfuse_host,
    )
    return [CallbackHandler(public_key=public_key)], client


def _psycopg_connection_string(database_url: str | None = None) -> str:
    url = database_url or settings.database_url
    return make_url(url).set(drivername="postgresql").render_as_string(
        hide_password=False
    )


async def _load_user_name(user_id: UUID) -> str | None:
    async with SessionLocal() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
    return user.name if user is not None else None


def _message_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(block.get("text", "")) for block in content if isinstance(block, dict)
        )
    return str(content)


def _confirmation_input(response: str) -> tuple[bool, str | None]:
    normalized = response.strip().casefold()
    if normalized in {"yes", "y"}:
        return True, None
    if normalized in {"no", "n", "cancel"}:
        return False, None
    return False, response.strip()


async def _invoke_turn(graph, question: str, config: dict) -> dict:
    result = await graph.ainvoke(
        {
            "messages": [HumanMessage(content=question)],
            "write_actions_this_turn": 0,
        },
        config=config,
    )
    while result.get("__interrupt__"):
        pause = result["__interrupt__"][0].value
        confirmation = pause.get("confirmation", "Confirm this action?")
        print(f"Confirmation: {confirmation}")
        print("Type yes to approve, no to cancel, or enter a new message to cancel and continue.")
        try:
            response = input("Confirm: ")
        except EOFError:
            response = "no"
        approved, new_message = _confirmation_input(response)
        result = await graph.ainvoke(
            Command(resume={"approved": approved}), config=config
        )
        if new_message:
            print("Action cancelled. Handling your message as a new turn.")
            return await _invoke_turn(graph, new_message, config)
    return result


async def _chat(user_id: UUID, thread_id: str, model: ChatGroq) -> None:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    callbacks, langfuse_client = _langfuse_setup()
    try:
        async with AsyncPostgresSaver.from_conn_string(
            _psycopg_connection_string()
        ) as checkpointer:
            await checkpointer.setup()
            graph = build_graph(checkpointer, model=model)
            config = graph_run_config(
                user_id=str(user_id), thread_id=thread_id, callbacks=callbacks
            )
            print(f"Thread ID: {thread_id}")
            print("Type /exit to end this chat. Write actions require your confirmation.")
            while True:
                try:
                    question = input("You: ").strip()
                except EOFError:
                    break
                if question.lower() in {"/exit", "/quit"}:
                    break
                if not question:
                    continue
                try:
                    result = await _invoke_turn(graph, question, config)
                    print(f"Agent: {_message_text(result['messages'][-1].content)}")
                except Exception as exc:
                    print(f"Agent run failed: {exc}", file=sys.stderr)
    finally:
        if langfuse_client is not None:
            langfuse_client.flush()
            langfuse_client.shutdown()


async def _main() -> int:
    args = _parser().parse_args()
    try:
        model = _require_model_settings()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    user_name = await _load_user_name(args.user_id)
    if user_name is None:
        print(f"No seeded demo user found for {args.user_id}.", file=sys.stderr)
        return 2
    thread_id = args.thread_id or str(uuid4())
    if len(thread_id) > 128:
        print("Thread ID must be at most 128 characters.", file=sys.stderr)
        return 2

    print(f"Signed in as {user_name} ({args.user_id}).")
    await _chat(args.user_id, thread_id, model)
    return 0


def main() -> None:
    try:
        exit_code = asyncio.run(_main())
    except KeyboardInterrupt:
        print("\nChat ended.")
        exit_code = 0
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
