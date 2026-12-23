from Web.models import PageVersions


def test_page_versions_declares_one_live_version_index():
    index = next(
        candidate
        for candidate in PageVersions.__table__.indexes
        if candidate.name == "uq_engine_page_versions_live_page"
    )

    assert index.unique is True
    assert [column.name for column in index.columns] == ["page_id"]
    assert str(index.dialect_options["postgresql"]["where"]) == "live_version IS TRUE"
