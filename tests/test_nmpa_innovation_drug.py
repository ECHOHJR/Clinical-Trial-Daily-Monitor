from __future__ import annotations

from datetime import date

from clinical_monitor.config import Settings
from clinical_monitor.sources.nmpa_innovation_drug import NMPAInnovationDrugSource


def test_parse_list_items_extracts_innovation_drug_links_from_yaopin_homepage() -> None:
    source = NMPAInnovationDrugSource(Settings())
    html = """
    <html>
      <body>
        <div class="py-list-box">
          <ul>
            <li>
              <a href="../zhuanti/cxylqx/cxypxx/20260528144708157.html">国家药监局批准安尼妥单抗注射液上市</a>
              <span>(2026-05-28)</span>
            </li>
            <li>
              <a href="../yaopin/ypggtg/index.html">药品公告通告</a>
              <span>(2026-05-28)</span>
            </li>
          </ul>
        </div>
      </body>
    </html>
    """

    items = source._parse_list_items(html)

    assert items == [
        {
            "title": "国家药监局批准安尼妥单抗注射液上市",
            "published_date": date(2026, 5, 28),
            "detail_url": "https://www.nmpa.gov.cn/zhuanti/cxylqx/cxypxx/20260528144708157.html",
            "detail_slug": "20260528144708157.html",
        }
    ]


def test_parse_detail_html_extracts_title_pubdate_body_and_key_fields() -> None:
    source = NMPAInnovationDrugSource(Settings())
    html = """
    <html>
      <head>
        <meta name="PubDate" content="2026-05-28 14:46" />
        <meta name="ArticleTitle" content="国家药监局批准安尼妥单抗注射液上市" />
      </head>
      <body>
        <div class="text">
          <p>近日，国家药品监督管理局通过优先审评审批程序批准上海津曼特生物科技有限公司申报的安尼妥单抗注射液（商品名：恩尼妥）上市，该品种联合化疗适用于治疗既往至少接受过一种含曲妥珠单抗治疗方案的局部晚期或转移性HER2阳性成人胃或胃食管结合部腺癌患者。</p>
        </div>
      </body>
    </html>
    """

    detail = source._parse_detail_html(html)

    assert detail["title"] == "国家药监局批准安尼妥单抗注射液上市"
    assert detail["published_date"] == date(2026, 5, 28)
    assert detail["drug"] == "安尼妥单抗注射液"
    assert detail["sponsor"] == "上海津曼特生物科技有限公司"
    assert detail["indication"] == "治疗既往至少接受过一种含曲妥珠单抗治疗方案的局部晚期或转移性HER2阳性成人胃或胃食管结合部腺癌患者"
    assert "优先审评审批程序" in str(detail["content_text"])


def test_map_item_builds_normalized_record_for_innovation_drug_page() -> None:
    source = NMPAInnovationDrugSource(Settings())
    item = {
        "title": "国家药监局批准安尼妥单抗注射液上市",
        "published_date": date(2026, 5, 28),
        "detail_url": "https://www.nmpa.gov.cn/zhuanti/cxylqx/cxypxx/20260528144708157.html",
        "detail_slug": "20260528144708157.html",
    }
    detail = {
        "title": "国家药监局批准安尼妥单抗注射液上市",
        "published_date": date(2026, 5, 28),
        "drug": "安尼妥单抗注射液",
        "sponsor": "上海津曼特生物科技有限公司",
        "indication": "HER2阳性成人胃或胃食管结合部腺癌患者",
        "content_text": "正文摘要",
    }

    record = source._map_item(item, detail, "<html>detail</html>")

    assert record.source == "nmpa_innovation_drug"
    assert record.source_record_id == "20260528144708157.html"
    assert record.title == "国家药监局批准安尼妥单抗注射液上市"
    assert record.drug == "安尼妥单抗注射液"
    assert record.sponsor == "上海津曼特生物科技有限公司"
    assert record.indication == "HER2阳性成人胃或胃食管结合部腺癌患者"
    assert record.first_published_date == date(2026, 5, 28)
    assert record.detail_url == item["detail_url"]
    assert record.raw_hash