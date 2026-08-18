from arxivstream.ingestion.arxiv import normalize_arxiv_id, parse_atom

ATOM = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2401.01234v2</id>
    <updated>2024-02-01T00:00:00Z</updated>
    <published>2024-01-02T00:00:00Z</published>
    <title>
      A Useful Paper
    </title>
    <summary>An abstract.</summary>
    <author><name>Ada Lovelace</name></author>
    <category term="cs.AI"/>
    <link href="https://arxiv.org/pdf/2401.01234v2" type="application/pdf"/>
  </entry>
</feed>
"""


def test_parse_atom_preserves_version_and_metadata() -> None:
    paper = parse_atom(ATOM)[0]
    assert paper.arxiv_id == "2401.01234v2"
    assert paper.title == "A Useful Paper"
    assert paper.authors == ("Ada Lovelace",)
    assert paper.categories == ("cs.AI",)
    assert paper.pdf_url.endswith("2401.01234v2")


def test_normalize_arxiv_id_accepts_urls_and_pdf_suffix() -> None:
    assert normalize_arxiv_id("https://arxiv.org/abs/2401.01234v2") == "2401.01234v2"
    assert normalize_arxiv_id("https://arxiv.org/pdf/2401.01234.pdf") == "2401.01234"
