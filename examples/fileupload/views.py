import pathlib
import orjson
from collections import defaultdict
from html_resources.library import Library
from html_resources.resources import JSResource, CSSResource
from http import HTTPStatus
from kettu.conditions import evaluate_conditions
from kettu.exceptions import HTTPError
from kettu.headers import ContentDisposition, ETag
from wolfsgi.core.resolvers import Params
from wolfsgi.core.resolvers.routing import Router, APIView
from wolfsgi.wsgi import FileWrapperResponse, Request, Response
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.templates import Templates

from .storage import Storage, Uploader


router = Router()
HERE = pathlib.Path(__file__).parent.resolve()
TEMPLATES = Templates(HERE / 'templates')


filepond_css = CSSResource(
    "/filepond.css",
    root="https://unpkg.com/filepond@^4/dist",
    crossorigin="anonymous"
)

filepond_js = JSResource(
    "/filepond.js",
    root="https://unpkg.com/filepond@^4/dist",
    crossorigin="anonymous",
    bottom=True
)

library = Library.from_discovery('example', HERE / "static")
upload = library.bind('upload.js', dependencies=(filepond_css, filepond_js))


@router.register('/')
class Index(APIView):

    @responds(formats.HTML, resources=(upload,))
    @renderer(template=TEMPLATES['views/index'], layout_name=None)
    def GET(self, request: Request):
        storage = request.get(Storage)
        result = defaultdict(list)
        files = []
        for ticket in storage.infos:
            try:
                files.append(storage.info(ticket))
            except FileNotFoundError:
                pass  # Deleted in the meantime.
        for info in files:
            result[info.metadata["field"]].append({
                "id": info.ticket,
                "name": info.metadata["filename"],
                "size": info.size,
                "type": info.metadata["content_type"],
            })
        # The names of the files come from the visitors: one with "</script>"
        # would close the tag that holds this JSON.
        existing = orjson.dumps(result).decode().replace("<", "\\u003c")
        return {
            "existing_files_json": existing,
            "files": files,
        }

    def POST(self, request: Request):
        return Response.redirect(request.root_path)

    def PUT(self, request: Request):
        data = request.data.form
        # metadata + file
        assert len(data) == 2
        field, metadata = data[0]
        field, fileobj = data[1]
        uploader = request.get(Uploader)
        metadata = orjson.loads(metadata)
        metadata.update({
            "field": field,
            "filename": fileobj.filename,
            "content_type": fileobj.content_type
        })
        uid = uploader.upload(fileobj, metadata)
        return Response(200, body=uid, headers={
            "Content-Type": "text/plain; charset=utf-8"
        })

    def DELETE(self, request: Request):
        storage = request.get(Storage)
        try:
            storage.delete(request.query.get('ticket', ''))
        except FileNotFoundError:
            raise HTTPError(404)
        return Response(200)


@router.register('/files/{ticket}')
def download(request: Request):
    storage = request.get(Storage)
    try:
        info = storage.info(request.get(Params)['ticket'])
    except FileNotFoundError:
        raise HTTPError(404)

    # The checksum is the version of the file. With it, a browser doesn't
    # download the same file again, and can resume a download.
    etag = ETag(info.checksums['sha256'])
    status = evaluate_conditions(request.headers, request.method, etag)
    if status == HTTPStatus.PRECONDITION_FAILED:
        raise HTTPError(status)
    if status == HTTPStatus.NOT_MODIFIED:
        response = Response(status)
    else:
        response = FileWrapperResponse(storage.open(info.ticket), headers={
            "Accept-Ranges": "bytes",
            "Content-Type": info.metadata["content_type"],
            # The type comes from the visitors: the browser must not display
            # a page or a script as a part of this site.
            "X-Content-Type-Options": "nosniff",
        })
        response.headers.content_disposition = ContentDisposition(
            "attachment", info.metadata["filename"])
    response.headers.etag = etag
    return response
