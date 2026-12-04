from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.api.template_revision import template_revision_guard
from app.db.models import TemplateVersion


class RevisionFillingClient(TestClient):
    """Send the current template revision on guarded writes that omit it.

    Most API tests check a feature, not the revision guard. A request that already
    names ``expectedRevision`` is sent unchanged, so conflict tests still choose
    their own revision.
    """

    def request(
        self, method: str, url: Any, *, params: Any = None, **kwargs: Any
    ) -> httpx.Response:
        parts = urlsplit(str(url))
        query = httpx.QueryParams(params) if params is not None else httpx.QueryParams()
        if (
            "expectedRevision" not in query
            and "expectedRevision" not in httpx.QueryParams(parts.query)
        ):
            version_id = self._guarded_version_id(method, parts.path)
            if version_id is not None:
                with self.app.state.database.session() as session:
                    version = session.get(TemplateVersion, version_id)
                if version is not None:
                    params = query.set("expectedRevision", str(version.revision))
        return super().request(method, url, params=params, **kwargs)

    def _guarded_version_id(self, method: str, path: str) -> str | None:
        for route in self.app.routes:
            if (
                isinstance(route, APIRoute)
                and method.upper() in route.methods
                and any(d.call is template_revision_guard for d in route.dependant.dependencies)
            ):
                match = route.path_regex.fullmatch(path)
                if match is not None:
                    return match.groupdict().get("version_id")
        return None
