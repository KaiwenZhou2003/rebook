"""把示例书《思考，快与慢》重新放回书架（不调用 API）。

用法：.venv/bin/python -m scripts.seed_demo
"""
from app import db, demo

if __name__ == "__main__":
    db.init()
    demo.seed()
