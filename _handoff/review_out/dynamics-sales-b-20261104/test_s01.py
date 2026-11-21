import sys
sys.path.insert(0, r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend")

import os
os.environ["LUNATECH_DATABASE_READONLY_CONNECTION_VERIFIED"] = "1"

from app.services.chat_service import ChatService
from app.core.config import Settings
from app.auth.models import User, SqlGrant
from datetime import datetime, timezone, timedelta

grant = SqlGrant(
    id="test-grant",
    user_id="owner",
    target_database="lunatech_crm",
    roles=["db_datareader"],
    created_at=datetime.now(timezone.utc),
    expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    max_queries=1000,
    max_rows_per_query=100
)

user = User(
    id="test-owner",
    username="owner",
    role="owner",
    sql_grant=grant
)

settings = Settings()
cs = ChatService(settings)

q = "قدیمی‌ترین تیکت باز چیه؟"
print("Running question:", q)
try:
    res = cs.respond(q, session_id="test_session_s01", user=user, provider_mode="auto", model_override="gemini-3.5-flash-lite")
    print("Result status:", res.meta.get("status"))
    print("Result reason:", res.meta.get("reason"))
    print("Result meta:", res.meta)
    print("Result answer:", res.answer)
except Exception as e:
    import traceback
    traceback.print_exc()
