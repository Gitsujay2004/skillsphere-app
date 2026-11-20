from motor.motor_asyncio import AsyncIOMotorClient
from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from beanie import init_beanie

from app.core.config import settings
from app.models.user import User
from app.models.match_request import MatchRequest
from app.models.session import Session
from app.models.review import Review
from app.models.chat import Chat, Message
from app.models.quiz_result import QuizResult
from app.models.quiz_cache import QuizCache
from app.models.live_session import LiveSession
from app.models.notification import Notification
from app.models.skill_progress import SkillProgress
from app.models.resume_analysis import ResumeAnalysis

_motor_client: AsyncIOMotorClient = None
_database = None
_gridfs_bucket: AsyncIOMotorGridFSBucket = None


def get_database():
    return _database


def get_gridfs_bucket() -> AsyncIOMotorGridFSBucket:
    return _gridfs_bucket


async def init_db():
    global _motor_client, _database, _gridfs_bucket

    _motor_client = AsyncIOMotorClient(settings.mongo_uri)
    _database = _motor_client[settings.mongo_db_name]
    _gridfs_bucket = AsyncIOMotorGridFSBucket(_database)

    await init_beanie(
        database=_database,
        document_models=[User, MatchRequest, Session, Review, Chat, Message, QuizResult, QuizCache, LiveSession, Notification, SkillProgress, ResumeAnalysis],
    )
    print(f"[DB] MongoDB connected via Beanie: {settings.mongo_uri}/{settings.mongo_db_name}")
