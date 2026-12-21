"""Aggregate v1 API router."""

from fastapi import APIRouter

from app.api.v1 import actions, analytics, auth, brands, conversations, ndr_events, shipments

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth.router)
api_v1_router.include_router(brands.router)
api_v1_router.include_router(ndr_events.router)
api_v1_router.include_router(shipments.router)
api_v1_router.include_router(actions.router)
api_v1_router.include_router(conversations.router)
api_v1_router.include_router(analytics.router)
