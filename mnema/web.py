from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import forms, llm, search
from .store import Conflict, Missing, database_path, initialize, session

STATIC = Path(__file__).with_name('static')
ROOT = '/api/projects/{pid}'
ITEM = ROOT + '/entries/{key}'


def seed(store):
    names = {p['name'].lower() for p in store.projects()}
    name, number = 'Atlas', 1
    while name.lower() in names:
        number += 1
        name = f'Atlas ({number})'
    pid = store.create_project(name, is_demo=True)['id']

    def decide(title, body, reason, source, replaces=None):
        draft = store.add(pid, kind='decision', title=title, body=body, reason=reason,
                          source=source, replaces=replaces)
        return store.review(pid, draft['id'], revision=draft['revision'], approve=True)['id']

    old = decide('包管理器', '使用 npm 安装依赖。', '最初只有一个应用。', '初始化记录')
    decide('包管理器', '改用 pnpm，执行 pnpm install。', '前端和文档站需要统一管理工作区依赖。',
           '工程例会：合并两个仓库后，统一改用 pnpm。', old)
    store.add(pid, kind='note', title='本地预览', body='在仓库根目录执行 pnpm dev，打开 http://localhost:5173。',
              source='开发手册')
    release = decide('发布流程', '构建预览站，人工验收后部署到生产环境。', '上线前检查地图能否正常加载。', '上线清单')
    store.add(pid, kind='decision', title='发布流程', body='CI 先运行 pnpm check:tiles，检查失败就停止发布。通过后再构建预览站，人工验收并部署。',
              reason='上次发布漏了两张地图瓦片，人工抽查没有发现。', source='发布复盘：把瓦片完整性检查加进 CI。', replaces=release)
    return store.project(pid)


def create_app(path: Path | None = None):
    db = path or database_path()

    @asynccontextmanager
    async def lifespan(app):
        initialize(db)
        yield

    app = FastAPI(title='Mnema', lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])

    @app.middleware('http')
    async def local_browser(request: Request, call_next):
        origin = request.headers.get('origin')
        if origin and origin != f'{request.url.scheme}://{request.headers["host"]}':
            return JSONResponse({'detail': '仅允许同源请求。'}, 403)
        response = await call_next(request)
        response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(Missing)
    @app.exception_handler(Conflict)
    async def store_error(request, exc):
        return JSONResponse({'detail': str(exc)}, 404 if isinstance(exc, Missing) else 409)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({'detail': '输入无效，请核对必填内容、字段长度与编号。'}, 422)

    @app.get('/')
    def home():
        return FileResponse(STATIC / 'index.html')

    app.mount('/static', StaticFiles(directory=STATIC), name='static')

    @app.get('/api/status')
    def status():
        return {'dense': search.dense_enabled(), 'llm': llm.configured(), 'model': llm.model_name()}

    @app.get('/api/projects')
    def projects():
        with session(db) as store:
            return store.projects()

    @app.post('/api/projects', status_code=201)
    def create(data: forms.Project):
        with session(db, write=True) as store:
            return store.create_project(data.name)

    @app.post('/api/demo', status_code=201)
    def demo():
        with session(db, write=True) as store:
            return seed(store)

    @app.patch(ROOT)
    def change_project(pid: forms.Id, data: forms.ProjectEdit):
        with session(db, write=True) as store:
            return store.update_project(pid, **data.model_dump())

    @app.get(ROOT + '/entries')
    def entries(pid: forms.Id, kind: forms.Kind | None = None, state: forms.State | None = None,
                q: str = Query('', max_length=500), page: int = Query(1, ge=1, le=10**8),
                size: int = Query(15, ge=1, le=100)):
        with session(db) as store:
            return store.entries(pid, kind=kind, state=state, q=q.strip(), page=page, size=size)

    @app.post(ROOT + '/entries', status_code=201)
    def add(pid: forms.Id, data: forms.Entry):
        with session(db, write=True) as store:
            return store.add(pid, **data.model_dump())

    @app.get(ITEM)
    def get(pid: forms.Id, key: forms.Id):
        with session(db) as store:
            return store.get(pid, key)

    @app.patch(ITEM)
    def edit(pid: forms.Id, key: forms.Id, data: forms.Edit):
        with session(db, write=True) as store:
            return store.edit(pid, key, **data.model_dump())

    @app.delete(ITEM, status_code=204)
    def delete(pid: forms.Id, key: forms.Id, revision: forms.Id):
        with session(db, write=True) as store:
            store.delete_note(pid, key, revision)

    @app.post(ITEM + '/review')
    def review(pid: forms.Id, key: forms.Id, data: forms.Review):
        with session(db, write=True) as store:
            return store.review(pid, key, **data.model_dump())

    @app.get(ITEM + '/history')
    def history(pid: forms.Id, key: forms.Id):
        with session(db) as store:
            return store.history(pid, key)

    @app.post(ROOT + '/extract')
    def extract(pid: forms.Id, data: forms.Discussion):
        with session(db) as store:
            store.require(pid, writable=True)
        try:
            return llm.extract(data.text)
        except RuntimeError as exc:
            return JSONResponse({'detail': str(exc)}, 502)

    @app.post(ROOT + '/ask')
    def ask(pid: forms.Id, data: forms.Ask):
        try:
            with session(db) as store:
                matches = store.search(pid, data.question, data.history)
            result = llm.answer(data.question, matches, data.history) if llm.configured() else None
        except RuntimeError as exc:
            return JSONResponse({'detail': str(exc)}, 502)
        if result is not None and matches:
            with session(db) as store:
                for row in matches:
                    try:
                        current = store.get(pid, row['id'])
                    except Missing:
                        raise Conflict('回答期间引用的记录已删除，请重新提问。') from None
                    if current['revision'] != row['revision']:
                        raise Conflict('回答期间引用的记录已更新，请重新提问。')
        return {'answer': result, 'evidence': matches, 'mode': 'hybrid' if search.dense_enabled() else 'bm25'}

    return app


app = create_app()
