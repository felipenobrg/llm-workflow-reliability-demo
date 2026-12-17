from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CartArguments(StrictModel):
    cart_id: str = Field(min_length=1, max_length=64)


class AddArguments(CartArguments):
    product_id: str = Field(min_length=1, max_length=64)
    quantity: StrictInt = Field(ge=1, le=50)


class CheckoutArguments(CartArguments):
    confirmation_id: str = Field(min_length=1, max_length=64)


class HandoffArguments(CartArguments):
    reason: str = Field(min_length=1, max_length=160)


class AddProposal(StrictModel):
    tool: Literal["add_item"]
    arguments: AddArguments


class CheckoutProposal(StrictModel):
    tool: Literal["checkout"]
    arguments: CheckoutArguments


class HandoffProposal(StrictModel):
    tool: Literal["request_handoff"]
    arguments: HandoffArguments


Proposal = Annotated[AddProposal | CheckoutProposal | HandoffProposal, Field(discriminator="tool")]


class Confirmation(CartArguments):
    confirmed: StrictBool
