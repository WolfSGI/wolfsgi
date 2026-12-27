import pathlib
from rq import Queue
from rq.exceptions import NoSuchJobError
from rq.job import JobStatus
from kettu.exceptions import HTTPError
from wolfsgi.core.resolvers import Params
from wolfsgi.core.resolvers.routing import Router
from wolfsgi.core.decorators import ondemand
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi import Request, Response
from wolfsgi.wsgi.rendering.templates import Templates

from .tasks import roll_dice


router = Router()
HERE = pathlib.Path(__file__).parent.resolve()
TEMPLATES = Templates(HERE / 'templates')


@router.register('/')
@responds(formats.HTML)
@renderer(template=TEMPLATES['views/index'], layout_name=None)
def index(request: Request):
    return {}


@router.register('/jobs', methods=['POST'])
@ondemand
def start(request: Request, queue: Queue):
    job = queue.enqueue(roll_dice, 5)
    return Response.redirect(request.url_for('job', job_id=job.id))


@router.register('/jobs/{job_id}', name='job')
@responds(formats.HTML)
@renderer(template=TEMPLATES['views/job'], layout_name=None)
@ondemand
def follow(queue: Queue, params: Params):
    try:
        job = queue.job_class.fetch(
            params['job_id'], connection=queue.connection)
    except (NoSuchJobError, ValueError) as exc:
        # rq forgets a result after 500 seconds.
        raise HTTPError(404, "This job is unknown, or expired.") from exc
    status = job.get_status(refresh=False)
    return {
        'job': job,
        'status': status.value,
        'pending': status in (JobStatus.QUEUED, JobStatus.STARTED),
        'result': job.return_value()
    }
