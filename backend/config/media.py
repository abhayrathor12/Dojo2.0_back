"""Serve uploaded files (PDFs, videos, images, photos) through Django.

The frontend runs on another site (Vercel), so media needs CORS headers (the PDF
viewer fetches files) and permission to be framed by that site. Video seeking
needs HTTP Range support, which django.views.static.serve lacks.
"""
import mimetypes
import re
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.utils._os import safe_join
from django.views.decorators.clickjacking import xframe_options_exempt

RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


@xframe_options_exempt
def serve_media(request, path):
    try:
        full = Path(safe_join(settings.MEDIA_ROOT, path))
    except Exception:
        raise Http404
    if not full.is_file():
        raise Http404
    size = full.stat().st_size
    ctype = mimetypes.guess_type(full.name)[0] or "application/octet-stream"

    match = RANGE_RE.fullmatch(request.headers.get("Range", "").strip())
    if match and (match.group(1) or match.group(2)):
        if match.group(1):
            start = int(match.group(1))
            end = min(int(match.group(2)) if match.group(2) else size - 1, size - 1)
        else:  # suffix range: last N bytes
            start, end = max(size - int(match.group(2)), 0), size - 1
        if start > end or start >= size:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{size}"
            return resp
        with open(full, "rb") as fh:
            fh.seek(start)
            data = fh.read(end - start + 1)
        resp = HttpResponse(data, status=206, content_type=ctype)
        resp["Content-Range"] = f"bytes {start}-{end}/{size}"
    else:
        resp = FileResponse(open(full, "rb"), content_type=ctype)
        resp["Content-Length"] = str(size)
    resp["Accept-Ranges"] = "bytes"
    resp["Cache-Control"] = "public, max-age=86400"
    ancestors = " ".join(["'self'", *settings.MEDIA_FRAME_ANCESTORS])
    resp["Content-Security-Policy"] = f"frame-ancestors {ancestors}"
    return resp
