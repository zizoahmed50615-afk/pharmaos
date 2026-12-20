"""Response classes for the routes that answer with a file, not with JSON.

Why a class per media type, in one place. FastAPI documents a route's success body
from its `response_class`, and it defaults to `JSONResponse`. A route that builds a
`Response` by hand and forgets `response_class` therefore publishes a schema saying
`application/json` while the body is a CSV, an XLSX or a zip - and anything generated
from that schema (the harness contract exporter, a client, a test that parses the
response) tries to read a file as JSON and fails in a way that looks like a server bug.

`GET /api/v1/stocktake/sessions/{session_id}/export.csv` was exactly that: text/csv on
the wire, application/json in the schema, because FastAPI took the handler's `-> object`
annotation as its response model. Naming the media type here, and passing
`response_class=`, is what makes the schema and the body agree.
"""

from fastapi.responses import Response

CSV_MEDIA_TYPE = "text/csv; charset=utf-8"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ZIP_MEDIA_TYPE = "application/zip"


class CsvResponse(Response):
    """A CSV download. The charset is in the media type because the content is Arabic."""

    media_type = CSV_MEDIA_TYPE


class XlsxResponse(Response):
    """A spreadsheet download (the catalogue export and its import template)."""

    media_type = XLSX_MEDIA_TYPE


class ZipResponse(Response):
    """A bundle of files (the tax inspection bundle)."""

    media_type = ZIP_MEDIA_TYPE
