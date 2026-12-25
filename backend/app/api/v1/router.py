"""Aggregates every v1 endpoint router; mounted at /api/v1 in main.py."""

from fastapi import APIRouter

from app.api.v1 import auth, chat, health, ops

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(chat.router)
api_v1_router.include_router(ops.router)
