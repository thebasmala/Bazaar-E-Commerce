from pydantic import BaseModel


class PaymentRequest(BaseModel):
    simulate_failure: bool = False


class PaymentRead(BaseModel):
    id: int
    order_id: int
    amount: str
    currency: str
    provider_reference: str | None

    model_config = {"from_attributes": True}


class OrderPaymentResponse(BaseModel):
    order_id: int
    status: str
    payment: PaymentRead | None = None
