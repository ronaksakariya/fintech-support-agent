import pytest

from app.agent.replies import policy_excerpt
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
    assert "5 business days" in excerpt and "same DemoPay balance" in excerpt
    assert excerpt in failed[0].content and len(excerpt.split()) <= 60
    assert "fictional demo policy" not in excerpt
