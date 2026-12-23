"""Re-tagging with a new schema version must keep the old tags in the archive, once."""
import duckdb

from tagging.tag_articles import ARCHIVE_OLD_VERSIONS, DDL


def test_old_versions_are_archived_once_before_re_tagging(tmp_path):
    con = duckdb.connect(str(tmp_path / "t.duckdb"))
    con.execute(DDL)
    con.execute("""insert into tagging.article_tags (article_id, brands, schema_version)
                   values ('a1', ['Kering'], 2), ('a2', ['Nike'], 3)""")

    assert con.execute(ARCHIVE_OLD_VERSIONS, [3]).fetchone()[0] == 1     # only the v2 row
    assert con.execute(ARCHIVE_OLD_VERSIONS, [3]).fetchone()[0] == 0     # idempotent

    # Re-tagging a1 overwrites it in article_tags; the v2 version survives in the archive.
    con.execute("insert or replace into tagging.article_tags (article_id, brands, schema_version) "
                "values ('a1', ['Gucci'], 3)")
    assert con.execute("select brands, schema_version from tagging.article_tags_archive").fetchall() \
        == [(["Kering"], 2)]
