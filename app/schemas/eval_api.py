"""Exact request/response schemas for the mandatory challenge evaluation endpoints."""

from __future__ import annotations

from pydantic import BaseModel, Field


class EvalMessageItem(BaseModel):
    text: str


class EvalCreateConversationRequest(BaseModel):
    awb: str = Field(min_length=1, max_length=64)
    tms_api_key: str = Field(min_length=1, max_length=256)


class EvalCreateConversationResponse(BaseModel):
    conversation_id: str
    messages: list[EvalMessageItem]


class EvalSendMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class EvalSendMessageResponse(BaseModel):
    messages: list[EvalMessageItem]
