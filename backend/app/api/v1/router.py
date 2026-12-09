from fastapi import APIRouter

from app.api.v1 import admin, auth, direct_transfers, documents, feedback, jobs, tools, transfers

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(tools.router)
api_router.include_router(jobs.router)
api_router.include_router(documents.router)
api_router.include_router(direct_transfers.router)
api_router.include_router(transfers.router)
api_router.include_router(feedback.router)
api_router.include_router(admin.router)
