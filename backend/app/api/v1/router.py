from fastapi import APIRouter

from app.api.v1 import (
    admin,
    auth,
    chat,
    classes,
    curriculum,
    documents,
    events,
    gpa,
    health,
    notices,
    pyq,
    study,
    timetables,
)

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(auth.router)
router.include_router(admin.router)
router.include_router(chat.router)
router.include_router(classes.router)
router.include_router(curriculum.router)
router.include_router(documents.router)
router.include_router(events.router)
router.include_router(gpa.router)
router.include_router(notices.router)
router.include_router(pyq.router)
router.include_router(study.router)
router.include_router(timetables.router)
