# Three-minute assignment demo

Publish `Invoice-Desk-Demo.mp4` on Loom or YouTube. The MP4 is stored alongside this guide in the local workspace. Share the published viewing link with the GitHub repository and the [two-page Pilot Pack](Invoice-Desk-Pilot-Pack.pdf).

| Time | What the video shows |
| --- | --- |
| 0:00–0:26 | Manual entry and the upload-to-review workflow |
| 0:26–1:07 | Harbor Stationery goes from upload to an automatic outcome and a SQL record |
| 1:07–1:59 | Northline has an obscured total. The reviewer opens the invoice and holds it pending evidence |
| 1:59–2:28 | Juniper is future-dated. A simulated vendor correction is verified and recorded |
| 2:28–3:00 | SQL count reconciliation and 30-day pilot targets |

For a fresh take, start the app with an empty `INVOICE_DB`. Upload the five supplied cases from `samples/` with the file picker. Run `python -m scripts.sql_outcomes <database>` to show the rows. A clean model run has three automatic rows and two open reviews. If you demonstrate a verified correction, the same five IDs remain and the current ledger becomes three automatic, one open review and one reviewed.
