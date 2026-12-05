import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

# src.settings 在导入期读取环境变量并立即建 engine；接口测试会再覆盖成内存
# SQLite，这里给一个可导入的 sqlite 占位 URL（JWT 至少 32 字节）。
os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/zhe-ming-placeholder.db")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-0123456789")
os.environ.setdefault("JWT_ISSUER", "test-issuer")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SEED_DEMO", "false")
