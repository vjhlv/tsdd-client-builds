"""回归测试：确保 u_enpu_approval 初始化与启动自愈不会在 TangSengDaoDao user 表遗留 NULL zone/phone"""

from __future__ import annotations

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from enpu_oa.config import build_settings
from enpu_oa.im_notifier import _ensure_approval_bot_sql


def _create_mock_tsdd_user_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE `user` (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uid VARCHAR(40) NOT NULL DEFAULT '',
                    name VARCHAR(100) NOT NULL DEFAULT '',
                    short_no VARCHAR(40) NOT NULL DEFAULT '',
                    zone VARCHAR(20) DEFAULT NULL,
                    phone VARCHAR(100) DEFAULT NULL,
                    robot SMALLINT NOT NULL DEFAULT 0,
                    search_by_phone SMALLINT NOT NULL DEFAULT 1,
                    search_by_short SMALLINT NOT NULL DEFAULT 1,
                    sex SMALLINT NOT NULL DEFAULT 0,
                    category VARCHAR(40) NOT NULL DEFAULT '',
                    role VARCHAR(40) NOT NULL DEFAULT '',
                    status SMALLINT NOT NULL DEFAULT 1,
                    is_destroy SMALLINT NOT NULL DEFAULT 0
                )
                """
            )
        )
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def test_approval_bot_insert_sets_non_null_zone_and_phone():
    db = _create_mock_tsdd_user_session()
    settings = build_settings()
    try:
        _ensure_approval_bot_sql(db, settings)
        row = db.execute(
            text(
                "SELECT uid, zone, phone, robot, search_by_phone, search_by_short "
                "FROM `user` WHERE uid = :uid"
            ),
            {"uid": settings.approval_bot_uid},
        ).fetchone()
        assert row is not None
        assert row[0] == settings.approval_bot_uid
        assert row[1] == "0086"
        assert row[2] == ""
        assert row[3] == 1
        assert row[4] == 0
        assert row[5] == 0
    finally:
        db.close()


def test_approval_bot_startup_heals_legacy_null_zone_and_phone():
    db = _create_mock_tsdd_user_session()
    settings = build_settings()
    try:
        # 模拟历史版本已插入的 zone=NULL, phone=NULL 脏数据
        db.execute(
            text(
                "INSERT INTO `user` (uid, name, short_no, zone, phone, sex, category, role, status, is_destroy) "
                "VALUES (:uid, '审批通知', 'enpu_oa', NULL, NULL, 1, 'system', 'system', 1, 0)"
            ),
            {"uid": settings.approval_bot_uid},
        )
        db.commit()

        _ensure_approval_bot_sql(db, settings)

        null_cnt = db.execute(
            text("SELECT COUNT(*) FROM `user` WHERE zone IS NULL OR phone IS NULL")
        ).scalar_one()
        assert null_cnt == 0

        row = db.execute(
            text("SELECT zone, phone FROM `user` WHERE uid = :uid"),
            {"uid": settings.approval_bot_uid},
        ).fetchone()
        assert row == ("0086", "")
    finally:
        db.close()
