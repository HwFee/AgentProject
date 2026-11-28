import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from config.database import LocalSession, async_engine
from config.logging_config import setup_logging
from crud.chat_message import ChatMessageCRUD
from crud.report import ReportCRUD
from models import Base
from routers import admin as admin_router
from routers import artifact as artifact_router
from routers import report, stream, user
from routers.report import skills_router
from schemas.responses import ApiResponse
from services.event_bus import event_bus
from utils.exceptions import AppException

setup_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    event_bus.register_loop(asyncio.get_running_loop())
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        async with LocalSession() as db:
            cleaned = await ReportCRUD.mark_orphan_running_tasks_failed(db)
            if cleaned:
                logger.warning(f"[Startup] 清理了 {cleaned} 个超时孤儿任务")
            cleaned_msgs = await ChatMessageCRUD.mark_orphan_pending_messages_failed(db)
            if cleaned_msgs:
                logger.warning(f"[Startup] 清理了 {cleaned_msgs} 条中断的对话消息")
            healed_titles = await ReportCRUD.heal_placeholder_titles(db)
            if healed_titles:
                logger.info(f"[Startup] 自动回填替换了 {healed_titles} 个报告占位标题")
    except Exception as e:
        logger.warning(f"[Startup] 孤儿任务检查跳过: {e}")
    yield


app = FastAPI(lifespan=lifespan)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 导入路由

app.include_router(user.router)
app.include_router(report.router)
app.include_router(skills_router)
app.include_router(artifact_router.router)
app.include_router(stream.router)
app.include_router(admin_router.router)

# 挂载静态文件目录
app.mount("/static", StaticFiles(directory="images"), name="static")


# 注册全局异常处理
@app.exception_handler(AppException)
async def app_exception_handler(_request: Request, exc: AppException):
    return JSONResponse(
        status_code=exc.status_code,
        content=ApiResponse(
            status_code=exc.status_code, message=exc.message, data=exc.data
        ).model_dump(),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError):
    msg = (
        f"参数校验错误: {exc.errors()[0].get('msg')}"
        if exc.errors()
        else "参数校验失败"
    )
    return JSONResponse(
        status_code=422,
        content=ApiResponse(
            status_code=422, message=msg, data=exc.errors()
        ).model_dump(),
    )


@app.exception_handler(Exception)
async def global_exception_handler(_request: Request, exc: Exception):
    logger.error(f"系统未捕获错误: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content=ApiResponse(
            status_code=500, message="服务器内部错误", data=None
        ).model_dump(),
    )


@app.get("/")
async def root():
    return {"message": "Welcome to the FastAPI Backend!"}


@app.get("/health", response_model=ApiResponse)
async def check_health() -> ApiResponse:
    return ApiResponse(status_code=200, message="Healthy", data=None)
