from app.api.v1._route_groups import routes_matching

router = routes_matching(lambda path: path.startswith("/curriculum/"))
