"""Central model import mechanism so Alembic metadata includes every model."""
from app.models.ai_evaluation import AIEvaluation
from app.models.ingestion_job import IngestionJob
from app.models.partner import Partner
from app.models.processing_job import ProcessingJob
from app.models.publication import Publication
from app.models.social_account import SocialAccount
from app.models.source import Source
from app.models.video import Video

__all__ = [
    "Partner",
    "Source",
    "Video",
    "ProcessingJob",
    "Publication",
    "IngestionJob",
    "AIEvaluation",
    "SocialAccount",
]
