# CiteGuard

**English** · [简体中文](README_CN.md) · [Sample bibliography](examples/sample_refs.bib) · [AGPL-3.0-only](LICENSE)

CiteGuard is a free, open-source tool for checking and formatting references. Paste a bibliography or a list of DOIs, compare entries with publication records, and export a reference list for Word or LaTeX in GB/T 7714-2015, IEEE, or APA 7 style.

**No account, sign-in, or API key required.** Format references offline or run an online check to verify authors, publication years, venues, and DOIs.

## Quick start

Install [Python 3.9 or newer](https://www.python.org/downloads/). Download and extract the project, then open a terminal in the directory containing `pyproject.toml` and run the following commands.

```bash
python -m pip install -e .
citeguard web
```

The [local web app](http://127.0.0.1:8765) opens in your browser. Keep the terminal open while you work and press `Ctrl+C` to stop the server. If your shell cannot find `citeguard`, use `python -m citeguard.cli web`.

### Try formatting offline

The web interface is in Chinese. Click **载入示例** (load example) and select **Word → GB/T 7714-2015**. Under **自定义排版** (custom formatting), enter `2` in the **最多显示** (maximum authors) box. The preview updates immediately. Copy it to Word or download a `.docx` file.

The screenshot shows the same setting applied to two BibTeX entries. The input on the left keeps every author. The preview on the right lists the first two.

![CiteGuard with the author limit set to 2, minus and plus buttons beside the input, and a Word preview showing two names followed by et al.](docs/citeguard.png)

### Check two DOIs online

Paste these lines into **文献输入** (reference input), select **Word → IEEE**, and click **联网核查并排版** (check online and format).

```text
10.1038/nature14539
10.1109/CVPR.2016.90
```

The first DOI identifies a journal article in *Nature* and the second a CVPR conference paper. Once the lookup succeeds, the preview fills in the authors, titles, and venues. In the results below, click **打开文献** to open the source or expand **自动更新** to review individual changes.

To explore the checker’s warnings, import the [sample file](examples/sample_refs.bib). It includes a deliberately incorrect year and a fictional paper.

## Import and export

Drop a `.bib` or `.txt` file into the app, or paste a reference list from Word. For plain text, use one entry per line. Consecutively numbered entries can span multiple lines. Check the entry count and pay attention to line breaks, author names, and punctuation in titles.

| Writing workflow | Tab | How to use the output |
| --- | --- | --- |
| Word or WPS | **Word** | Download an editable `.docx` or click **复制到 Word** (copy to Word) and choose **Keep Source Formatting** when pasting |
| LaTeX template using BibTeX | **BibTeX** | Download the `.bib` file. Citation keys are preserved by default. If you enable **统一引用键** (normalize keys), update your `\cite{...}` commands as well |
| Manually maintained LaTeX bibliography | **LaTeX** | Insert the `thebibliography` fragment from the `.tex` file near the end of your document. Your template controls numbering and fonts |
| Submission form | **纯文本** (plain text) | Copy the text or download a `.txt` file with the formatted wording and punctuation |

For Word input, paste just the bibliography. CiteGuard does not import full `.docx` files or edit in-text citation fields. Keep a copy of your original BibTeX file because complex macros, string definitions, and comments may be lost during conversion.

## Customize the reference list

After choosing a style, set the fields to display across the bibliography or adjust individual entries. Titles are always included. Missing fields are skipped.

### Set the author limit

On the **Word**, **LaTeX**, or **纯文本** (plain text) tab, open **自定义排版** and check **作者** (authors). Enter a number in **最多显示** or use **− / +**. Either action switches **作者数量** (author count) to custom mode. Selecting **自定义** first focuses the box and selects the number for editing.

| Author count | What appears in the reference list |
| --- | --- |
| 跟随样式 · Follow style | GB/T lists the first 3 when there are more than 3 authors. IEEE lists only the first when there are more than 6. APA 7 lists the first 19 and the last when there are more than 20. |
| 显示全部 · Show all | Lists every known author and keeps an omission marker if the source already left out names. |
| 自定义 · Custom | Enter a whole number from 1 to 9999. A limit of 2 keeps both names on a two-author paper. Longer lists show the first two names followed by “等” or “et al.” |

**To show all authors for the second entry only**, set **应用范围** (scope) to **全部文献** (all entries) and enter the limit for the list. Then click the second entry in the Word preview or select it under **应用范围**. Choose **显示全部**. Click **跟随全部** to restore all global settings for that entry.

### Choose which fields to display

To show a DOI only for the second entry, follow these steps.

1. Under **自定义排版** (custom formatting), select **全部文献** (all entries) and uncheck DOI.
2. Select the second entry under **应用范围** and check DOI.
3. Review the preview and export.

| Category | Options |
| --- | --- |
| Bibliographic fields | Authors, publication year, journal or conference name, volume, issue, pages, and article number |
| Event and publisher details | Conference dates, event location, publisher, and place of publication |
| Links | DOI and a fallback URL for entries without a DOI. Display a DOI as a link or with a DOI prefix |
| Numbering and typography | Numbering style, starting number, and italics for journal and proceedings titles. Word also supports separate Latin and Chinese fonts, font size, line spacing, paragraph spacing, hanging indent, and alignment |

CiteGuard’s IEEE style includes the publication year and issue number when available. It omits conference locations and exact event dates by default. Hiding the issue number (`no.`) leaves the article number (`Art. no.`) intact. Field visibility affects the formatted bibliography. The verification details and BibTeX export retain the available metadata.

Click **记住全局设置** to save global preferences in this browser. Editing the input clears per-entry settings and verification results. All styles preserve input order. Before submission, check the required ordering, title capitalization, and journal abbreviations against your publisher’s instructions.

## Interpret verification results

CiteGuard looks up DOI and arXiv identifiers first and can also search by title. It uses Crossref, OpenAlex, DBLP, and arXiv. Reliable matches automatically update the preview and exports. CiteGuard keeps the original entry when the evidence is insufficient or candidates conflict.

| Result | What to check |
| --- | --- |
| 已匹配 · Matched | Open the source to confirm you have the intended version |
| 信息偏差 · Metadata mismatch | Review changes to the authors, year, venue, volume, issue, and pages |
| 正式发表 · Published version found | Check whether you intended to cite the preprint or the published paper |
| 未匹配 · No match | Double-check the title and DOI, then search the publisher’s website. The databases may lack coverage |
| 未能核实 · Unverified | Check data source availability, add an identifier, or retry later |
| 中文跳过 · Chinese title skipped | For a Chinese title without a DOI, CiteGuard skips the database search. Add a DOI and try again |

**可能重复** flags entries with the same DOI or normalized title. Entries stay in their original order. Searching or filtering the results leaves the full export intact. Download the HTML report to keep a record of the checks.

## Academic integrity and disclaimer

**A match cannot establish whether a paper supports a claim. A missing match does not prove a reference was fabricated.** Read the original work and check the authors, edition, quotations, and page numbers. Verify AI-generated references before citing them. Authors remain responsible for what they submit.

CiteGuard assists with reference checking and formatting. Third-party databases may have gaps, update delays, rate limits, or outages. Follow the terms of each service you use.

CiteGuard is provided as is, without warranty of accuracy or completeness of the checks, metadata, or formatting. To the extent permitted by applicable law, copyright holders and contributors disclaim liability for losses arising from use of the software or inability to use it. See [sections 15–17 of the license](LICENSE).

## Privacy notice and caching

- The default local app formats references on your computer. If you use a hosted instance, its server receives your input. For confidential or unpublished material, run CiteGuard locally and format offline.
- Online checks send titles, DOIs, or arXiv identifiers to the relevant databases. If you enter an optional contact email, Crossref and OpenAlex may receive it. Each provider handles this information under its own privacy policy.
- CiteGuard caches query results on the machine running the app. Cached results are valid for seven days by default. Disable caching under **核查设置** (verification settings), set `CITEGUARD_CACHE_DIR` to choose a directory, or run `citeguard clear-cache` to clear existing entries.
- Saved formatting preferences exclude references and contact email addresses. Verification reports contain original entries and changes. Review them before sharing.

## Command line

Run these examples from the project root. The CLI checks references online by default. Use `--offline` for format conversion only.

```bash
# Generate Word and LaTeX bibliographies offline
citeguard check examples/sample_refs.bib --offline --format ieee --output-docx refs.docx --output-tex refs.tex

# Check online and export BibTeX plus HTML and JSON reports
citeguard check examples/sample_refs.bib -o cleaned.bib --report-html report.html --report-json report.json

# List all options
citeguard check --help
```

| Option or command | Purpose |
| --- | --- |
| `--format gbt7714`, `--format ieee`, `--format apa` | Choose a style. Add `--output-text refs.txt` to save a plain-text bibliography |
| `--show-event-location`, `--show-event-date`, `--hide-issue` | Include conference locations or dates, or hide issue numbers in IEEE output |
| `--no-cache`, `citeguard clear-cache` | Bypass the cache for one run or clear the local query cache |
| `--fail-on-hallucination` | Exit with code 2 if an online check flags a `suspected_hallucination`. Check the JSON report separately for `unverified` entries |

Offline runs do not generate verification reports. Use distinct paths for the input and each output file.

## Contributing

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

When reporting a parsing or formatting issue, include a minimal anonymized example, the selected style, the actual output, and the expected result.

## Our open source commitment and license

We aim to keep CiteGuard’s core checking and formatting features free and open source. Students, educators, and researchers can run them locally without an account or subscription. Visit the [project repository](https://github.com/Hot-Maker/CiteGuard) to browse the source, report issues, or contribute.

Copyright (c) 2026 CiteGuard Contributors

This version is licensed under the [GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`). **Commercial use and paid services are permitted.** If you redistribute the software, follow the license requirements for preserving notices, licensing the work, and providing Corresponding Source.

If you modify CiteGuard and users interact with your version remotely over a network, section 13 requires you to prominently offer all such users access to the Corresponding Source of that version at no charge. For example, point the **源代码** (source code) link in the footer to the complete source and build instructions for the deployed version.

Copies previously distributed under the [MIT license](https://github.com/Hot-Maker/CiteGuard/blob/dba7fe1a6de643137a34d5f68b9668a7f1eb229c/LICENSE) remain available under those terms.
