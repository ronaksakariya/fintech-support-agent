import json

import pytest

from app.agent.replies import policy_excerpt, render
from app.agent.tools_read import search_policies
from app.rag.retrieve import retrieve_policies


@pytest.mark.asyncio
@pytest.mark.model_download
async def test_policy_questions_return_citations_and_unrelated_query_returns_none() -> None:
    examples = (
        ("What is the fee after my first five ATM withdrawals this month?", "Fees and Charges"),
        ("Can I block a lost card instantly?", "Card Blocking, Lost Cards, and Replacement"),
        ("How long do I have to raise a transaction dispute?", "Transaction Disputes and Chargebacks"),
        ("Will support ask me for my OTP, PIN, or CVV?", "Fraud Awareness and Account Security"),
    )

    for query, expected_title in examples:
        results = await retrieve_policies(query)
        assert results
        assert any(result.document_title == expected_title for result in results)
        assert all(result.document_title and result.section_title and result.chunk_id for result in results)

    assert await retrieve_policies("What temperature should I bake sourdough bread?") == []

    query = "Failed payments that were debited, reversal window and when the money is returned"
    failed = await retrieve_policies(query)
    assert failed[0].section_title == "Failed payments that were debited"
    excerpt = policy_excerpt(failed[0].content, query)
    assert "5 business days" in excerpt and "same Meridian balance" in excerpt
    assert excerpt in failed[0].content and len(excerpt.split()) <= 60
    assert "fictional demo policy" not in excerpt

    query = "Suspected duplicate payments same merchant same amount within 10 minutes dispute"
    results = await retrieve_policies(query)
    source = results[0]
    assert source.section_title == "Suspected duplicate payments"
    data = {"results": [vars(source)]}
    reply = render("search_policies", data, {"query": query})
    assert "within 10 minutes" in reply
    assert "If the merchant confirms that one payment was duplicated" in reply
    assert "reversed within 3 business days" in reply
    assert "If the merchant does not confirm the duplicate, the customer should raise a complaint" in reply
    assert "identify both transaction entries" in reply
    assert source.section_title in reply

    args = {"query": "Blocking a card confirm a block request selected card", "section_title": "Blocking a card"}
    blocking = json.loads(await search_policies.ainvoke(args))
    assert blocking["results"][0]["section_title"] == "Blocking a card"
    reply = render("search_policies", blocking, args, detail="card_blocking_steps")
    assert "ask “Block my card.”" in reply
    assert "select **Block card** to confirm" in reply
    assert "Card Blocking, Lost Cards, and Replacement · Blocking a card" in reply
