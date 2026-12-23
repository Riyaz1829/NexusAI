"""Build the synthetic sample document corpus for the RAG assistant and its evaluation.

All documents describe a FICTIONAL company, "Larkspur Home Goods Ltd". They were written
for this project, contain no real personal data, and are labelled as synthetic inside
every file. Writes PDF, DOCX, Markdown and TXT files to samples/documents/.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "samples" / "documents"
NOTE = "Synthetic document for the NexusAI demo. Larkspur Home Goods Ltd is a fictional company."

ANNUAL_REPORT = [  # one list item per PDF page
    ("Chair's letter", [
        "Larkspur Home Goods Ltd is a UK retailer of furniture, lighting and soft furnishings. This report covers "
        "the financial year ended 31 March 2025 (FY2025).",
        "Group revenue rose 7.2% to GBP 48.6 million, driven by growth in our online channel, which now accounts "
        "for 38% of total sales. Like-for-like store sales grew 2.1%.",
        "We opened two new stores, in Leeds and Bristol, bringing the estate to 27 stores. At the year end we "
        "employed 640 colleagues across stores, two distribution centres and our head office in Manchester.",
    ]),
    ("Financial highlights", [
        "Gross margin improved to 41.3% (FY2024: 40.1%) as we renegotiated freight contracts and reduced discounting.",
        "Operating profit was GBP 5.9 million, an operating margin of 12.1%. Net cash at the year end was "
        "GBP 7.4 million and the company has no long-term borrowings.",
        "Capital expenditure was GBP 3.2 million, mainly on the two new stores and a new warehouse management system.",
        "The board proposes a final dividend of 4.5 pence per share.",
    ]),
    ("Customers and marketing", [
        "Our active customer base grew to 312,000 customers who purchased at least once in the last twelve months.",
        "The repeat purchase rate was 46%, and our Net Promoter Score rose from 47 to 52.",
        "Term-deposit style financing offers were piloted with a partner bank: customers could spread payments over "
        "12 months. Telephone campaigns for this offer converted at 11.3% overall.",
        "Marketing spend was 6.8% of revenue. Email remains our most efficient channel, with an average return of "
        "GBP 9 for every GBP 1 spent.",
    ]),
    ("Outlook and principal risks", [
        "For FY2026 we are targeting revenue of GBP 52 million and plan to open three further stores.",
        "Principal risks are freight and shipping costs, supplier concentration (our top three suppliers provide 34% "
        "of the cost of goods sold), and weaker consumer spending on large household items.",
        "We are reducing supplier concentration by qualifying two additional upholstery manufacturers in Portugal.",
    ]),
]

TRAVEL_POLICY = [
    ("Scope and approval", [
        "This policy applies to all Larkspur colleagues travelling on company business.",
        "Any trip with an estimated total cost above GBP 1,500 must be approved in advance by a director.",
        "International travel always requires director approval, regardless of cost.",
        "Bookings must be made through the company travel portal at least 14 days in advance where possible.",
    ]),
    ("Spending limits", [
        "Hotel accommodation is reimbursed up to GBP 140 per night in London and up to GBP 110 per night elsewhere "
        "in the UK.",
        "Meals are reimbursed up to GBP 35 per day when staying away overnight. Alcohol is not reimbursed.",
        "Use of a personal car is reimbursed at 45 pence per mile for the first 10,000 business miles in a tax year.",
        "Standard class rail travel is required for journeys under three hours; first class needs director approval.",
    ]),
    ("Claims", [
        "Expense claims must be submitted within 30 days of the expense being incurred.",
        "An itemised receipt is required for every expense above GBP 10.",
        "Claims are paid in the next monthly payroll after approval by the line manager.",
        "Misuse of the corporate card is treated as gross misconduct.",
    ]),
]

MARKETING_POLICY = [
    ("Purpose", "This policy sets the rules for contacting customers about offers, including telephone, email and "
                "SMS campaigns. It applies to all marketing activity run by Larkspur or its partners."),
    ("Consent", "Customers may only be contacted for marketing if they have given opt-in consent. Consent must be "
                "recorded with the date, channel and wording shown to the customer."),
    ("Contact frequency", "A customer may receive at most three campaign contacts per calendar quarter across all "
                          "channels combined."),
    ("Re-contacting customers who declined", "A customer who declines an offer must not be contacted about the "
                                             "same offer again for 90 days. A customer who has declined the same "
                                             "offer twice must be excluded from that offer permanently."),
    ("Telephone campaigns", "Telephone calls are allowed only between 09:00 and 19:00, Monday to Saturday. Calls "
                            "must not be made on public holidays."),
    ("Suppression and opt-out", "Opt-out requests must be added to the suppression list within 48 hours, and every "
                                "campaign list must be checked against the suppression list before use."),
    ("Data retention", "Customer marketing data is kept for 24 months after the customer's last purchase and then "
                       "deleted."),
    ("Accountability", "The Head of Marketing owns this policy and reviews it every 12 months."),
]

RETURNS_MD = f"""# Larkspur Returns and Warranty Guide

> {NOTE}

## Returns

- Most items can be returned within **30 days** of delivery with proof of purchase.
- Items must be unused and in their original packaging.
- Made-to-order and custom upholstered items cannot be returned unless faulty.
- Refunds are issued to the original payment method within **14 days** of us receiving the item.

## Collection of large items

We collect large furniture items for a fee of GBP 39 per order. Collection is free if the item is faulty.

## Warranty

| Product group | Warranty period |
|---|---|
| Furniture frames | 5 years |
| Upholstery fabric and foam | 2 years |
| Lighting and electricals | 2 years |
| Rugs and soft furnishings | 1 year |

The warranty covers manufacturing defects. It does not cover accidental damage, normal wear, or damage caused by
not following the care instructions.

## How to make a claim

Contact customer care with your order number and photographs of the fault. We aim to respond within 3 working days.
"""

SECURITY_TXT = f"""LARKSPUR IT SECURITY STANDARD (version 3.1)
{NOTE}

1. PASSWORDS
Passwords must be at least 12 characters long. Passwords must not be reused across company systems.
Password managers approved by IT may be used.

2. MULTI-FACTOR AUTHENTICATION
Multi-factor authentication (MFA) is mandatory for email, remote access (VPN) and all finance systems.

3. DEVICES
All company laptops must use full-disk encryption. Devices must lock automatically after 5 minutes of inactivity.
Personal devices may access email only through the approved mobile management app.

4. INCIDENT REPORTING
Suspected security incidents, including lost devices and phishing emails that were clicked, must be reported to the
IT service desk within 24 hours.

5. ACCESS REVIEWS
Line managers review their team's system access every 6 months. Leavers' accounts are disabled on their last day.

6. BACKUPS
Business systems are backed up daily. Backups are kept for 35 days and restore tests are carried out every quarter.
"""


def pdf(path: Path, title: str, pages: list[tuple[str, list[str]]]) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    ss = getSampleStyleSheet()
    story = []
    for i, (heading, paras) in enumerate(pages):
        if i == 0:
            story += [Paragraph(title, ss["Title"]), Paragraph(NOTE, ss["Italic"]), Spacer(1, 12)]
        story.append(Paragraph(heading, ss["Heading2"]))
        story += [Paragraph(p, ss["BodyText"]) for p in paras]
        if i < len(pages) - 1:
            story.append(PageBreak())
    SimpleDocTemplate(str(path), pagesize=A4, title=title, author="NexusAI sample corpus").build(story)


def docx_file(path: Path, title: str, sections: list[tuple[str, str]]) -> None:
    import docx

    d = docx.Document()
    d.add_heading(title, 0)
    d.add_paragraph(NOTE)
    for heading, text in sections:
        d.add_heading(heading, 1)
        d.add_paragraph(text)
    d.save(str(path))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    pdf(OUT / "Larkspur_Annual_Report_FY2025.pdf", "Larkspur Home Goods Ltd - Annual Report FY2025", ANNUAL_REPORT)
    pdf(OUT / "Larkspur_Travel_and_Expense_Policy.pdf", "Larkspur Travel and Expense Policy", TRAVEL_POLICY)
    docx_file(OUT / "Larkspur_Marketing_Contact_Policy.docx", "Larkspur Marketing Contact Policy", MARKETING_POLICY)
    (OUT / "Larkspur_Returns_and_Warranty.md").write_text(RETURNS_MD, encoding="utf-8")
    (OUT / "Larkspur_IT_Security_Standard.txt").write_text(SECURITY_TXT, encoding="utf-8")
    print("wrote", sorted(p.name for p in OUT.iterdir()))
