from fastapi import APIRouter

from .task_types import router as task_types_router

router = APIRouter()
router.include_router(task_types_router)
