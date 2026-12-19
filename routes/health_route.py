from fastapi import APIRouter
from controllers import health_controller

router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    return health_controller.get_health()


@router.get("/ai/test")
def ai_test():
    return health_controller.test_ai()
