"""Split the established knowledge endpoints into the documented API modules."""
from fastapi import APIRouter

from app.api.v1.data import router as _source


def routes_matching(predicate):
    router = APIRouter()
    for route in _source.routes:
        if predicate(route.path):
            route.tags = ["administration" if route.path.startswith("/admin") else route.tags[0]]
            router.routes.append(route)
    return router
