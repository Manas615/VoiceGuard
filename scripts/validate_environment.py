import importlib.util
import sys

required = ("fastapi", "sqlalchemy", "yaml", "pydantic")
missing = [name for name in required if importlib.util.find_spec(name) is None]
print({"python": sys.version, "missing_modules": missing})
raise SystemExit(bool(missing))
