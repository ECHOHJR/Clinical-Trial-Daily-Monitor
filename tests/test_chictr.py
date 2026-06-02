from __future__ import annotations

from datetime import date

from clinical_monitor.config import Settings
from clinical_monitor.sources.chictr import ChiCTRSource


def test_parse_list_html_extracts_rows_and_total_pages() -> None:
    source = ChiCTRSource(Settings())
    html = """
    <html>
      <body>
        <div>首页&lt;12345678910&gt;尾页 共 18 页 每页 10 条 合计 180 条数据</div>
        <table>
          <tr>
            <th>历史版本</th><th>注册号</th><th>注册题目</th><th>研究类型</th><th>注册时间</th>
          </tr>
          <tr>
            <td><a href="historyversionpub.html?regno=ChiCTR2600000001">历史版本</a></td>
            <td>ChiCTR2600000001</td>
            <td>
              <a href="showproj.html?proj=123456">试验标题</a>
              <p>示例医院</p>
            </td>
            <td>干预性研究</td>
            <td>2026/05/11</td>
          </tr>
        </table>
      </body>
    </html>
    """

    rows, total_pages = source._parse_list_html(html)

    assert total_pages == 18
    assert rows == [
        {
            "project_id": "123456",
            "registry_number": "ChiCTR2600000001",
            "title": "试验标题",
            "sponsor": "示例医院",
            "study_type": "干预性研究",
            "registration_date": date(2026, 5, 11),
        }
    ]


def test_map_record_extracts_expected_fields() -> None:
    source = ChiCTRSource(Settings())
    row = {
        "project_id": "123456",
        "registry_number": "ChiCTR2600000001",
        "title": "示例药物治疗示例疾病的随机对照研究",
        "sponsor": "示例医院",
        "study_type": "干预性研究",
        "registration_date": date(2026, 5, 11),
    }
    detail_html = """
    <html>
      <body>
        <table>
          <tr><td>注册号：</td><td>ChiCTR2600000001</td></tr>
          <tr><td>最近更新日期：</td><td>2026-05-12</td></tr>
          <tr><td>注册时间：</td><td>2026-05-11</td></tr>
          <tr><td>注册题目：</td><td>示例药物治疗示例疾病的随机对照研究</td></tr>
          <tr><td>研究课题的正式科学名称：</td><td>示例药物治疗示例疾病的随机对照试验</td></tr>
          <tr><td>研究实施负责（组长）单位：</td><td>示例医院</td></tr>
          <tr><td>研究疾病：</td><td>示例疾病</td></tr>
          <tr><td>研究目的：</td><td>验证示例药物对示例疾病的疗效与安全性</td></tr>
          <tr><td>Study phase：</td><td>2</td></tr>
          <tr><td>干预措施：</td><td>干预措施： 示例药物 10mg 每日一次 干预措施代码：</td></tr>
          <tr><td>主要结局指标：</td><td>主要终点A</td></tr>
          <tr><td>次要结局指标：</td><td>次要终点B</td></tr>
        </table>
      </body>
    </html>
    """

    record = source._map_record(row, detail_html)

    assert record.source == "chictr"
    assert record.source_record_id == "ChiCTR2600000001"
    assert record.registry_number == "ChiCTR2600000001"
    assert record.title == "示例药物治疗示例疾病的随机对照研究"
    assert record.drug == "示例药物"
    assert record.indication == "示例疾病"
    assert record.protocol_summary == "验证示例药物对示例疾病的疗效与安全性"
    assert record.study_phase == "2"
    assert record.primary_endpoint == "主要终点A"
    assert record.secondary_endpoint == "次要终点B"
    assert record.sponsor == "示例医院"
    assert record.first_published_date == date(2026, 5, 11)
    assert record.last_updated_date == date(2026, 5, 12)
    assert record.detail_url == "https://www.chictr.org.cn/showproj.html?proj=123456"
    assert record.raw_hash


def test_fetch_html_uses_http_client() -> None:
    source = ChiCTRSource(Settings())

    class _Response:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        @property
        def text(self) -> str:
            return "<html>ok</html>"

    class _Client:
        def __init__(self) -> None:
            self.called_with = None

        def get(self, url: str, headers: dict[str, str]):
            self.called_with = (url, headers)
            return _Response()

        def request(self, method: str, url: str, **kwargs):
            self.called_with = (url, kwargs.get("headers", {}))
            return _Response()

    client = _Client()

    html = source._fetch_list_html(client, 3)

    assert html == "<html>ok</html>"
    assert client.called_with == (
        "https://www.chictr.org.cn/searchproj.html?page=3&btngo=btn",
        {
            "Referer": "https://www.chictr.org.cn/searchproj.html",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
        },
    )
