from uuid import UUID

from pydantic import BaseModel, Field, StrictBool


class DemoUser(BaseModel):
    id: UUID
    name: str
    profile: str
    scenario: str


class DemoLoginRequest(BaseModel):
    user_id: UUID


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class CardResponse(BaseModel):
    id: UUID
    last4: str
    network: str
    status: str


class TransactionResponse(BaseModel):
    id: UUID
    reference_code: str
    merchant: str
    category: str
    direction: str
    payment_method: str
    transaction_type: str
    description: str
    amount_minor: int
    currency: str
    status: str
    debited: bool
    created_at: str


class MeResponse(BaseModel):
    id: UUID
    name: str
    balance_minor: int
    profile: str
    cards: list[CardResponse]
    recent_transactions: list[TransactionResponse]


class ChatRequest(BaseModel):
    thread_id: str | None = None
    message: str = Field(min_length=1)


class ResumeRequest(BaseModel):
    thread_id: str
    confirmation_id: UUID
    approved: StrictBool
