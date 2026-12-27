"""Write the Tableau workbook (.twbx) for the home care dashboard: three pages, synthetic data only.

A .twbx is a zip of the workbook XML plus its data. The data goes in as .hyper extracts, because
Tableau Public refuses to open a workbook with live CSV connections.
Run: pip install lxml tableauhyperapi && python build_workbook.py "Home Care Dashboard v3.twbx"
"""
import csv
import re
import sys
import tempfile
import uuid
import zipfile
from datetime import date, datetime
from pathlib import Path
from lxml import etree
from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter, SchemaName, SqlType,
                             TableDefinition, TableName, Telemetry)

HERE = Path(__file__).resolve().parent
OUT = sys.argv[1]
SOURCES = {n: HERE.parent / "sql" / "tableau_exports" / f"tableau_{n}.csv" for n in ("shifts", "caregivers", "clients")}
SOURCES |= {n: HERE / f"tableau_{n}.csv" for n in ("tenure_bands", "months")}
USER = "http://www.tableausoftware.com/xml/user"
# Same header that Tableau Public 2026.3.3 writes. Do not use <ManifestByVersion/>: this build then
# demands elements that its own files do not contain. SortTagCleanup is needed for <computed-sort>.
BUILD = "2026.3.3 (20263.26.1214.1327)"
FEATURES = ["AnimationOnByDefault", "MarkAnimation", "ObjectModelEncapsulateLegacy", "ObjectModelTableType",
            "SchemaViewerObjectModel", "SheetIdentifierTracking", "SortTagCleanup", "WindowsPersistSimpleIdentifiers"]
BLUE, INK, GREY = "#2a6f97", "#1f2d3a", "#5b6b7a"

INTS = set("""overtime_flag fill_flag visit_flag late_minutes on_time_flag after_exit_flag max_hours_week tenure_days
scheduled_shifts completed_shifts call_offs call_offs_last_4_weeks low_hours long_distance recent_call_offs short_tenure
reason_count at_risk_flag zip authorized_hours_week band_order exits headcount hires""".split())
REALS = set("""scheduled_hours delivered_hours distance_miles notice_hours_before_shift hours_to_fill reliability_score
reliability_controlled hours_per_week overtime_hours avg_distance_miles hours_last_4_weeks authorized_hours_period
caregiver_months exits_per_100_months""".split())
DATES = {"scheduled_date", "week_start", "hire_date", "exit_date", "start_date", "month_end"}
TIMES = {"scheduled_end", "clock_in_time", "clock_out_time", "posted_at", "filled_at"}
REMOTE = {"string": "129", "integer": "20", "real": "5", "date": "133", "datetime": "135"}


FORMATS = {"hours_last_4_weeks": "n#,##0.0", "avg_distance_miles": "n#,##0.0", "exits_per_100_months": "n#,##0.0"}
CAPTIONS = {"caregiver_id": "Caregiver", "tenure_days": "Days employed", "hours_last_4_weeks": "Hours, last 4 weeks",
            "avg_distance_miles": "Average miles", "call_offs_last_4_weeks": "Call-offs, last 4 weeks",
            "tenure_band_days": "Days employed"}
SQL = {"string": SqlType.text(), "integer": SqlType.big_int(), "real": SqlType.double(), "date": SqlType.date(),
       "datetime": SqlType.timestamp()}
READ = {"string": str, "integer": int, "real": float, "date": date.fromisoformat, "datetime": datetime.fromisoformat}


def uid(key):
    return "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, "home-care/" + key)).upper() + "}"


def el(parent, tag, text=None, **attrs):
    node = etree.SubElement(parent, tag)
    for k, v in attrs.items():
        k = f"{{{USER}}}{k[3:].replace('_', '-')}" if k.startswith("u__") else k.rstrip("_").replace("_", "-")
        node.set(k, str(v))
    node.text = text
    return node


def dtype(col):
    return ("integer" if col in INTS else "real" if col in REALS else "date" if col in DATES
            else "datetime" if col in TIMES else "string")


class Source:
    """One Tableau data source over one .hyper extract holding one or more related tables."""

    def __init__(self, key, caption, tables, links=(), calcs=()):
        self.name, self.conn = f"federated.homecare{key}", f"hyper.homecare{key}"
        self.file = f"home_care_{key}.hyper"
        self.caption, self.tables, self.links = caption, tables, links
        self.fields, self.owner = {}, {}
        for t in tables:
            for col in self.header(t):
                local = col if col not in self.fields else f"{col} ({t})"
                kind = dtype(col)
                measure = kind in ("integer", "real") and col not in ("zip", "band_order")
                self.fields[local] = {
                    "caption": CAPTIONS.get(col, col.replace("_", " ").title()) + (f" ({t.title()})" if local != col else ""),
                    "datatype": kind, "name": f"[{local}]", "role": "measure" if measure else "dimension",
                    "type": "quantitative" if measure else "ordinal" if kind != "string" else "nominal"}
                if col in FORMATS:
                    self.fields[local]["default-format"] = FORMATS[col]
                self.owner[local] = (t, col)
        self.calcs = {}
        for i, (cap, kind, fmt, formula) in enumerate(calcs, 1):
            name = f"Calculation_10{i:02d}"
            self.calcs[cap] = name
            measure = kind != "string"
            self.fields[name] = {"caption": cap, "datatype": kind, "name": f"[{name}]",
                                 "role": "measure" if measure else "dimension",
                                 "type": "quantitative" if measure else "nominal"}
            if fmt:
                self.fields[name]["default-format"] = fmt
            self.owner[name] = (formula, re.findall(r"\[([^\]]+)\]", formula))

    @staticmethod
    def header(t):
        with open(SOURCES[t]) as f:
            return next(csv.reader(f))

    def table_name(self, t):
        return t if len(self.tables) > 1 else "Extract"

    def object_id(self, t):
        return f"{t}_" + uid(self.name + t).strip("{}").replace("-", "")

    def relation(self, parent, t):
        el(parent, "relation", connection=self.conn, name=self.table_name(t), table=f"[Extract].[{self.table_name(t)}]", type="table")

    def write_extract(self, hyper, folder):
        with Connection(hyper.endpoint, folder / self.file, CreateMode.CREATE_AND_REPLACE) as con:
            con.catalog.create_schema(SchemaName("Extract"))
            for t in self.tables:
                cols = self.header(t)
                table = TableDefinition(TableName("Extract", self.table_name(t)),
                                        [TableDefinition.Column(c, SQL[dtype(c)]) for c in cols])
                con.catalog.create_table(table)
                with open(SOURCES[t]) as f, Inserter(con, table) as ins:
                    for row in csv.DictReader(f):
                        ins.add_row([None if row[c] == "" else READ[dtype(c)](row[c]) for c in cols])
                    ins.execute()

    def add_column(self, parent, local):
        c = etree.SubElement(parent, "column")
        for k, v in sorted(self.fields[local].items()):
            c.set(k, v)
        if local.startswith("Calculation_"):
            el(c, "calculation", class_="tableau", formula=self.owner[local][0])

    def write(self, parent):
        ds = el(parent, "datasource", caption=self.caption, inline="true", name=self.name, version="18.1")
        con = el(ds, "connection", class_="federated")
        nc = el(el(con, "named-connections"), "named-connection", caption=self.caption, name=self.conn)
        el(nc, "connection", authentication="auth-none", author_locale="en_US", class_="hyper", dbname=f"Data/{self.file}",
           default_settings="yes", sslmode="", username="tableau_internal_user")
        holder = el(con, "relation", type="collection") if len(self.tables) > 1 else con
        for t in self.tables:
            self.relation(holder, t)
        raw = [f for f in self.fields if not f.startswith("Calculation_")]
        cols = el(con, "cols")
        for f in sorted(raw):
            t, col = self.owner[f]
            el(cols, "map", key=f"[{f}]", value=f"[{self.table_name(t)}].[{col}]")
        recs = el(con, "metadata-records")
        for i, f in enumerate(raw):
            t, col = self.owner[f]
            kind = dtype(col)
            r = el(recs, "metadata-record", class_="column")
            agg = {"string": "Count", "integer": "Sum", "real": "Sum"}.get(kind, "Year")
            for tag, text in [("remote-name", col), ("remote-type", REMOTE[kind]), ("local-name", f"[{f}]"),
                              ("parent-name", f"[{self.table_name(t)}]"), ("remote-alias", col), ("ordinal", str(i)),
                              ("local-type", kind), ("aggregation", agg), ("contains-null", "true")]:
                el(r, tag, text)
            if kind == "string":
                el(r, "collation", flag="0", name="LEN_RUS")
            el(r, "object-id", f"[{self.object_id(t)}]")
        el(ds, "aliases", enabled="yes")
        for t in self.tables:
            el(ds, "column", caption=t, datatype="table",
               name=f"[__tableau_internal_object_id__].[{self.object_id(t)}]", role="measure", type="quantitative")
        for f in self.fields:
            self.add_column(ds, f)
        el(ds, "layout", dim_ordering="alphabetic", measure_ordering="alphabetic", show_structure="true")
        el(ds, "date-options", start_of_week="monday")
        graph = el(ds, "object-graph")
        objs = el(graph, "objects")
        for t in self.tables:
            o = el(objs, "object", caption=t, id=self.object_id(t))
            self.relation(el(o, "properties", context=""), t)
        if self.links:
            rels = el(graph, "relationships")
            for left, right, a, b in self.links:
                rel = el(rels, "relationship")
                e = el(rel, "expression", op="=")
                el(e, "expression", op=f"[{a}]")
                el(e, "expression", op=f"[{b}]")
                el(rel, "first-end-point", object_id=self.object_id(left))
                el(rel, "second-end-point", object_id=self.object_id(right))


YES = "IF {} THEN 'Yes' ELSE 'No' END"
SHIFTS = Source("shifts", "Home care shifts", ["shifts", "clients"], [("shifts", "clients", "client_id", "client_id (clients)")], [
    ("Fill Rate", "real", "p0.0%", "SUM([fill_flag]) / SUM([visit_flag])"),
    ("Unfilled Shifts", "integer", "n#,##0", "SUM(IF [status]='unfilled' THEN 1 ELSE 0 END)"),
    ("Called Off", "integer", "n#,##0", "SUM(IF [status]='call_off' THEN 1 ELSE 0 END)"),
    ("Call-off Rate", "real", "p0.0%", "SUM(IF [status]='call_off' THEN 1 ELSE 0 END) / COUNT([caregiver_id])"),
    ("Late Rate", "real", "p0.0%", "1 - AVG([on_time_flag])"),
    ("Missed Rate", "real", "p0.0%", "1 - SUM([fill_flag]) / (SUM([visit_flag]) - SUM(IF [status]='cancelled_client' THEN 1 ELSE 0 END))"),
    ("Start Time", "string", None, "LEFT([scheduled_start], 5)"),
    ("Reason", "string", None, "REPLACE([call_off_reason], '_', ' ')"),
    ("Hours To Fill, First Posting", "real", "n#,##0.0", "AVG(IF [visit_flag]=1 THEN [hours_to_fill] END)"),
    ("Hours To Fill, Replacement", "real", "n#,##0.0", "AVG(IF [visit_flag]=0 THEN [hours_to_fill] END)"),
    ("Notice Before Call-off", "real", "n#,##0.0", "AVG([notice_hours_before_shift])"),
    ("Delivered Vs Authorized", "real", "p0.0%", "SUM([delivered_hours]) / SUM([authorized_hours_period])"),
    ("Miles", "string", None, "IF [distance_miles] <= 5 THEN '0 to 5' ELSEIF [distance_miles] <= 10 THEN '5 to 10' ELSEIF [distance_miles] <= 15 THEN '10 to 15' ELSEIF [distance_miles] <= 20 THEN '15 to 20' ELSEIF [distance_miles] > 20 THEN 'Over 20' END"),
    ("Average Miles", "real", "n#,##0.0", "AVG([distance_miles])"),
    ("Trip Length", "string", None, "IF [distance_miles] > 20 THEN 'Over 20 miles' ELSEIF [distance_miles] <= 20 THEN '20 miles or less' END"),
    ("Day Type", "string", None, "IF DATENAME('weekday', [scheduled_date]) = 'Saturday' OR DATENAME('weekday', [scheduled_date]) = 'Sunday' THEN 'Weekend' ELSE 'Weekday' END"),
    ("Unfilled Rate", "real", "p0.0%", "SUM(IF [status]='unfilled' THEN 1 ELSE 0 END) / SUM([visit_flag])"),
])
CARE = Source("caregivers", "Caregivers", ["caregivers"], (), [
    ("Active Caregivers", "integer", "n#,##0", "SUM(IF [status]='active' THEN 1 ELSE 0 END)"),
    ("Turnover 2026", "real", "p0.0%", "SUM(IF [exit_date] >= #2026-01-01# THEN 1 ELSE 0 END) / ((SUM(IF [hire_date] < #2026-01-01# AND (ISNULL([exit_date]) OR [exit_date] >= #2026-01-01#) THEN 1 ELSE 0 END) + SUM(IF [status]='active' THEN 1 ELSE 0 END)) / 2)"),
    ("Median Tenure", "real", "n#,##0.0", "MEDIAN(IF [status]='active' THEN [tenure_days] END)"),
    ("At-Risk Caregivers", "integer", "n#,##0", "SUM([at_risk_flag])"),
    ("Weekly Hours", "string", None, "IF [hours_per_week] < 15 THEN 'Under 15' ELSEIF [hours_per_week] < 25 THEN '15 to under 25' ELSEIF [hours_per_week] >= 25 THEN '25 and over' END"),
    ("Average Weekly Hours", "real", "n#,##0.0", "AVG([hours_per_week])"),
    ("Share Who Left", "real", "p0.0%", "SUM(IF [status]='left' THEN 1 ELSE 0 END) / COUNT([caregiver_id])"),
    ("Reliability Band", "string", None, "IF [status]='active' AND [reliability_score] < 0.65 THEN 'Under 65%' ELSEIF [status]='active' THEN STR(INT([reliability_score] * 20) * 5) + ' to ' + STR(INT([reliability_score] * 20) * 5 + 4) + '%' END"),
    ("Reliability", "real", "p0.0%", "AVG([reliability_score])"),
    ("At Risk", "string", None, YES.format("[at_risk_flag] = 1")),
    ("Offer Hours", "string", None, YES.format("[status]='active' AND [reliability_score] >= 0.8 AND [max_hours_week] - [hours_last_4_weeks] / 4 >= 8")),
    ("Spare Hours A Week", "real", "n#,##0.0", "AVG([max_hours_week] - [hours_last_4_weeks] / 4)"),
])
BANDS = Source("bands", "Tenure bands", ["tenure_bands"], (), [
    ("Exits Per 100 Caregiver-Months", "real", "n#,##0.0", "SUM([exits_per_100_months])"),
    ("Band Position", "integer", None, "SUM([band_order])")])
MONTHS = Source("months", "Months", ["months"], (), [
    ("Caregivers To Hire", "integer", "n#,##0", "CEILING(SUM([exits]) / COUNT([month_end]))"),
    ("Headcount At Month End", "integer", "n#,##0", "SUM([headcount])")])
ALL = (SHIFTS, CARE, BANDS, MONTHS)
FILTERS = ["city", "care_level"]


def pill(src, field, how):
    """Return (column-instance attributes, full reference) for a field used on a sheet."""
    local = src.calcs.get(field, field)
    prefix, derivation, kind, suffix = {
        "agg": ("usr", "User", "quantitative", "qk"), "dim": ("none", "None", "nominal", "nk"),
        "num": ("none", "None", "ordinal", "ok"),
        "day": ("wd", "Weekday", "ordinal", "ok"), "date": ("none", "None", "quantitative", "qk")}[how]
    name = f"[{prefix}:{local}:{suffix}]"
    return dict(column=f"[{local}]", derivation=derivation, name=name, pivot="key", type=kind), f"[{src.name}].{name}"


def shelf(refs):
    if not refs:
        return None
    text = refs[-1]
    for ref in reversed(refs[:-1]):
        text = f"({ref} / {text})"
    return text


def sheet(parent, src, name, title, mark, rows=(), cols=(), color=None, text=(), label=None, labels=False, note=None,
          week_range=None, drop_null=None, only_yes=None, sort=None, axis=None, page_filters=False, widths=None,
          align=None):
    """widths: {row field: pixels}, which also keeps the column headings that other sheets hide."""
    extra = [(f, "dim") for f in FILTERS] if page_filters else []
    extra += [(only_yes, "dim")] if only_yes else []
    extra += [sort[1]] if sort else []
    used = [*rows, *cols, *text, *([color] if color else []), *extra]
    P = lambda u: pill(src, *u)
    ws = el(parent, "worksheet", name=name)
    ft = el(el(el(ws, "layout-options"), "title"), "formatted-text")
    el(ft, "run", title, bold="true", fontcolor=INK, fontsize="11")
    if note:
        el(ft, "run", "Æ\n")
        el(ft, "run", note, fontcolor=GREY, fontsize="9")
    table = el(ws, "table")
    view = el(table, "view")
    el(el(view, "datasources"), "datasource", caption=src.caption, name=src.name)
    deps = el(view, "datasource-dependencies", datasource=src.name)
    locals_ = [src.calcs.get(f, f) for f, _ in used]
    for f in list(locals_):
        if f.startswith("Calculation_"):
            locals_ += src.owner[f][1]
    for f in sorted(set(locals_)):
        src.add_column(deps, f)
    for inst in sorted({P(u)[0]["name"]: P(u)[0] for u in used}.values(), key=lambda d: d["name"]):
        el(deps, "column-instance", **inst)
    slices = []
    if page_filters:
        for i, f in enumerate(FILTERS):
            inst, ref = pill(src, f, "dim")
            flt = el(view, "filter", class_="categorical", column=ref, filter_group=i + 2)
            el(flt, "groupfilter", function="level-members", level=inst["name"], u__ui_enumeration="all", u__ui_marker="enumerate")
            slices.append(ref)
    if week_range:
        ref = pill(src, "week_start", "date")[1]
        flt = el(view, "filter", class_="quantitative", column=ref, included_values="in-range")
        el(flt, "min", f"#{week_range[0]}#")
        el(flt, "max", f"#{week_range[1]}#")
        slices.append(ref)
    if drop_null:
        inst, ref = pill(src, drop_null, "dim")
        flt = el(view, "filter", class_="categorical", column=ref)
        g = el(flt, "groupfilter", function="except", u__ui_domain="relevant", u__ui_enumeration="exclusive", u__ui_marker="enumerate")
        el(g, "groupfilter", function="level-members", level=inst["name"])
        el(g, "groupfilter", function="member", level=inst["name"], member="%null%")
        slices.append(ref)
    if only_yes:
        inst, ref = pill(src, only_yes, "dim")
        flt = el(view, "filter", class_="categorical", column=ref)
        el(flt, "groupfilter", function="member", level=inst["name"], member='"Yes"',
           u__ui_domain="relevant", u__ui_enumeration="inclusive", u__ui_marker="enumerate")
        slices.append(ref)
    if sort:
        el(view, "computed-sort", column=P(sort[0])[1], direction=sort[2], using=P(sort[1])[1])
    if slices:
        s = el(view, "slices")
        for ref in slices:
            el(s, "column", ref)
    el(view, "aggregation", value="true")
    style = el(table, "style")
    axes = [(P(u)[1], scope) for scope, shelf_ in (("rows", rows), ("cols", cols)) for u in shelf_ if P(u)[0]["type"] == "quantitative"]
    if axes:
        rule = el(style, "style-rule", element="axis")
        if axis:
            el(rule, "encoding", attr="space", class_="0", field=P(axis[0])[1], field_type="quantitative", max=axis[2],
               min=axis[1], range_type="fixed", scope="rows", type="space")
        for ref, scope in axes:  # the chart title already says what the axis is
            el(rule, "format", attr="title", class_="0", field=ref, scope=scope, value="")
    if align:
        el(el(style, "style-rule", element="cell"), "format", attr="text-align", value=align)
    if widths:
        rule = el(style, "style-rule", element="header")
        for u in rows:
            el(rule, "format", attr="width", field=P(u)[1], value=widths[u[0]])
    elif rows or cols:
        rule = el(style, "style-rule", element="worksheet")
        for scope in ("cols", "rows"):
            el(rule, "format", attr="display-field-labels", scope=scope, value="false")
    if color:
        rule = el(style, "style-rule", element="mark")
        el(rule, "encoding", attr="color", field=P(color)[1], palette="orange_10_0", type="interpolated")
    pane = el(el(table, "panes"), "pane", selection_relaxation_option="selection-relaxation-allow")
    el(el(pane, "view"), "breakdown", value="auto")
    el(pane, "mark", class_=mark)
    if color or text:
        enc = el(pane, "encodings")
        if color:
            el(enc, "color", column=P(color)[1])
        for t in text:
            el(enc, "text", column=P(t)[1])
    if label:
        lab = el(el(pane, "customized-label"), "formatted-text")
        for words, attrs in label:
            el(lab, "run", words, **attrs)
    pst = el(el(pane, "style"), "style-rule", element="mark")
    if labels or text:
        el(pst, "format", attr="mark-labels-show", value="true")
        el(pst, "format", attr="mark-labels-cull", value="false" if labels else "true")
    if mark in ("Bar", "Line"):
        el(pst, "format", attr="mark-color", value=BLUE)
    el(table, "rows", shelf([P(r)[1] for r in rows]))
    el(table, "cols", shelf([P(c)[1] for c in cols]))
    el(ws, "simple-id", uuid=uid("sheet" + name))


def field_run(src, field, **attrs):
    return (f"<{pill(src, field, 'agg')[1]}>", attrs)


BIG = dict(bold="true", fontcolor=INK, fontsize="26")
SMALL = dict(fontcolor=GREY, fontsize="10")


def make_sheets(root):
    sheets = el(root, "worksheets")

    def card(src, name, title, field, **kw):
        sheet(sheets, src, name, title, "Text", text=[(field, "agg")], label=[field_run(src, field, **BIG)],
              align="center", **kw)

    # Page 1
    for name, title, f in [("KPI Fill rate", "Fill rate", "Fill Rate"), ("KPI Unfilled", "Unfilled shifts", "Unfilled Shifts"),
                           ("KPI Call-off rate", "Call-off rate", "Call-off Rate"), ("KPI Late", "Late arrivals (over 5 min)", "Late Rate")]:
        card(SHIFTS, name, title, f, page_filters=True)
    sheet(sheets, SHIFTS, "Fill rate by week", "Fill rate by week", "Line", rows=[("Fill Rate", "agg")], cols=[("week_start", "date")],
          note="Axis starts at 70%. Partial first and last weeks left out.",
          week_range=("2026-01-05", "2026-12-21"), axis=(("Fill Rate", "agg"), "0.7", "1"), page_filters=True)
    sheet(sheets, SHIFTS, "Unfilled by day", "Unfilled shifts by day of week", "Bar", rows=[("Unfilled Shifts", "agg")],
          cols=[("scheduled_date", "day")], labels=True, page_filters=True)
    sheet(sheets, SHIFTS, "Call-off reasons", "Call-offs by reason", "Bar", rows=[("Reason", "dim")], cols=[("Called Off", "agg")],
          labels=True, drop_null="Reason", sort=(("Reason", "dim"), ("Called Off", "agg"), "DESC"), page_filters=True)
    sheet(sheets, SHIFTS, "Missed visits heatmap", "Missed visits by day and start time", "Square",
          note="Share of visits not completed. Client cancellations left out.", rows=[("scheduled_date", "day")],
          cols=[("Start Time", "dim")], color=("Missed Rate", "agg"), text=[("Missed Rate", "agg")], page_filters=True)
    foot = ["Hours To Fill, First Posting", "Hours To Fill, Replacement", "Notice Before Call-off", "Delivered Vs Authorized"]
    strong = dict(bold="true", **SMALL)
    sheet(sheets, SHIFTS, "Footer facts", "More detail", "Text", text=[(f, "agg") for f in foot], page_filters=True, label=[
        ("Average time to fill: ", SMALL), field_run(SHIFTS, foot[0], **strong), (" hours first posting, ", SMALL),
        field_run(SHIFTS, foot[1], **strong), (" hours replacement.   Average notice before a call-off: ", SMALL),
        field_run(SHIFTS, foot[2], **strong), (" hours.   Delivered vs authorized hours: ", SMALL),
        field_run(SHIFTS, foot[3], **strong), (".", SMALL)])

    # Page 2
    card(CARE, "KPI Active", "Active caregivers", "Active Caregivers")
    card(CARE, "KPI Turnover", "Turnover, 2026", "Turnover 2026")
    card(CARE, "KPI Tenure", "Median tenure, active (days)", "Median Tenure")
    card(CARE, "KPI At risk", "Active caregivers at risk", "At-Risk Caregivers")
    for name, title, note in [
            ("Turnover by tenure", "Turnover by days employed", "Exits per 100 caregiver-months worked in each band."),
            ("Early check-ins", "Check in with new caregivers at 30, 60 and 90 days",
             "Exits per 100 caregiver-months, by days employed. Highest at 30 to 59 days.")]:
        sheet(sheets, BANDS, name, title, "Bar", note=note,
              rows=[("Exits Per 100 Caregiver-Months", "agg")], cols=[("tenure_band_days", "dim")], labels=True,
              sort=(("tenure_band_days", "dim"), ("Band Position", "agg"), "ASC"))
    sheet(sheets, CARE, "Hours vs turnover", "Share who left, by average weekly hours", "Bar",
          note="High at both ends. A pattern, not proof of cause.",
          rows=[("Share Who Left", "agg")], cols=[("Weekly Hours", "dim")], labels=True, drop_null="Weekly Hours",
          sort=(("Weekly Hours", "dim"), ("Average Weekly Hours", "agg"), "ASC"))
    sheet(sheets, SHIFTS, "Distance vs call-offs", "Call-off rate by distance to the client (miles)", "Bar",
          rows=[("Call-off Rate", "agg")], cols=[("Miles", "dim")], labels=True, drop_null="Miles",
          sort=(("Miles", "dim"), ("Average Miles", "agg"), "ASC"))
    sheet(sheets, CARE, "Reliability spread", "Active caregivers by reliability score", "Bar",
          note="Share of assigned shifts completed on time.",
          rows=[("Active Caregivers", "agg")], cols=[("Reliability Band", "dim")], labels=True, drop_null="Reliability Band",
          sort=(("Reliability Band", "dim"), ("Reliability", "agg"), "ASC"))
    sheet(sheets, CARE, "At-risk caregivers", "At-risk caregivers: two or more reasons", "Text",
          note="The last column is the reliability score.", only_yes="At Risk",
          rows=[("caregiver_id", "dim"), ("reasons", "dim"), ("tenure_days", "num"), ("hours_last_4_weeks", "num"),
                ("avg_distance_miles", "num"), ("call_offs_last_4_weeks", "num")], text=[("Reliability", "agg")], align="left",
          widths={"caregiver_id": 90, "reasons": 260, "tenure_days": 130, "hours_last_4_weeks": 170, "avg_distance_miles": 130,
                  "call_offs_last_4_weeks": 180})

    # Page 3
    sheet(sheets, CARE, "Offer more hours", "Offer more hours to reliable caregivers", "Bar",
          note="Spare hours a week. Active, reliability 80% or more, at least 8 hours under their maximum.",
          rows=[("caregiver_id", "dim")], cols=[("Spare Hours A Week", "agg")], labels=True, only_yes="Offer Hours",
          sort=(("caregiver_id", "dim"), ("Spare Hours A Week", "agg"), "DESC"))
    sheet(sheets, SHIFTS, "Cut long trips", "Cut assignments over 20 miles", "Bar", note="Call-off rate.",
          rows=[("Call-off Rate", "agg")], cols=[("Trip Length", "dim")], labels=True, drop_null="Trip Length")
    sheet(sheets, SHIFTS, "Weekend backup pool", "Build a weekend backup pool", "Bar", note="Share of visits left unfilled.",
          rows=[("Unfilled Rate", "agg")], cols=[("Day Type", "dim")], labels=True)
    card(MONTHS, "Hiring forecast", "Hire next month", "Caregivers To Hire",
         note="Average monthly exits in 2026, rounded up. Holds headcount steady.")
    sheet(sheets, MONTHS, "Headcount by month", "Headcount at month end", "Line", note="Axis starts at 60.",
          rows=[("Headcount At Month End", "agg")], cols=[("month_end", "date")], axis=(("Headcount At Month End", "agg"), "60", "90"))
    return sheets


def four(names, y=11, h=13):
    return {n: (1 + i * 24.5, y, 24.5, h) for i, n in enumerate(names)}


PAGES = [
    ("1 Operations Overview", "Operations Overview: are shifts being filled reliably?", True, {
        **four(["KPI Fill rate", "KPI Unfilled", "KPI Call-off rate", "KPI Late"]),
        "Fill rate by week": (1, 25, 62, 33), "Unfilled by day": (63, 25, 36, 33),
        "Call-off reasons": (1, 59, 38, 33), "Missed visits heatmap": (39, 59, 60, 33), "Footer facts": (1, 93, 98, 6)}),
    ("2 Caregivers", "Caregiver Reliability and Retention: who is reliable, and who may leave?", False, {
        **four(["KPI Active", "KPI Turnover", "KPI Tenure", "KPI At risk"]),
        "Turnover by tenure": (1, 25, 49, 24), "Hours vs turnover": (50, 25, 49, 24),
        "Distance vs call-offs": (1, 50, 49, 23), "Reliability spread": (50, 50, 49, 23),
        "At-risk caregivers": (1, 74, 98, 25)}),
    ("3 Recommendations", "Recommendations: what should management do next week?", False, {
        "Offer more hours": (1, 11, 36, 88), "Cut long trips": (37, 11, 31, 29), "Weekend backup pool": (68, 11, 31, 29),
        "Early check-ins": (37, 41, 62, 29), "Hiring forecast": (37, 71, 20, 28), "Headcount by month": (57, 71, 42, 28)}),
]


def make_page(dashboards, page, heading, page_filters, boxes):
    db = el(dashboards, "dashboard", name=page)
    el(db, "style")
    el(db, "size", maxheight=850, maxwidth=1200, minheight=850, minwidth=1200, sizing_mode="fixed")
    if page_filters:
        el(el(db, "datasources"), "datasource", caption=SHIFTS.caption, name=SHIFTS.name)
        deps = el(db, "datasource-dependencies", datasource=SHIFTS.name)
        for f in sorted(FILTERS):
            SHIFTS.add_column(deps, f)
        for f in sorted(FILTERS):
            el(deps, "column-instance", **pill(SHIFTS, f, "dim")[0])
    base = el(el(db, "zones"), "zone", h=100000, id=1, type_v2="layout-basic", w=100000, x=0, y=0)
    ids = iter(range(2, 100))

    def zone(x, y, w, h, border=True, runs=(), **attrs):
        z = el(base, "zone", h=int(h * 1000), id=next(ids), w=int(w * 1000), x=int(x * 1000), y=int(y * 1000), **attrs)
        if runs:
            ft = el(z, "formatted-text")
            for words, a in runs:
                el(ft, "run", words, **a)
        st = el(z, "zone-style")
        for k, v in [("border-color", "#d5dce2"), ("border-style", "solid" if border else "none"),
                     ("border-width", "1" if border else "0"), ("margin", "4")]:
            el(st, "format", attr=k, value=v)

    zone(1, 1, 64 if page_filters else 98, 9, border=False, type_v2="text", runs=[
        (heading, dict(bold="true", fontcolor=INK, fontsize="18")), ("Æ\n", {}),
        ("Synthetic data for 2026, with patterns built in on purpose. Not results from a real agency.", SMALL)])
    if page_filters:
        for x, f in ((66, "city"), (83, "care_level")):
            zone(x, 1, 16, 9, border=False, name="KPI Fill rate", param=pill(SHIFTS, f, "dim")[1], type_v2="filter", mode="checkdropdown")
    for name, box in boxes.items():
        zone(*box, name=name, **({"show_title": "false"} if name == "Footer facts" else {}))
    el(db, "simple-id", uuid=uid("dash" + page))


def build(folder):
    root = etree.Element("workbook", nsmap={"user": USER})
    for k, v in [("original-version", "18.1"), ("source-build", BUILD), ("source-platform", "mac"), ("version", "18.1")]:
        root.set(k, v)
    manifest = el(root, "document-format-change-manifest")
    for feature in FEATURES:
        el(manifest, feature)
    prefs = el(root, "preferences")
    el(prefs, "preference", name="ui.encoding.shelf.height", value="24")
    el(prefs, "preference", name="ui.shelf.height", value="26")
    sources = el(root, "datasources")
    for src in ALL:
        src.write(sources)
    sheets = make_sheets(root)
    dashboards = el(root, "dashboards")
    for page in PAGES:
        make_page(dashboards, *page)

    wins = el(root, "windows", source_height="30")
    for i, (page, _, _, boxes) in enumerate(PAGES):
        w = el(wins, "window", class_="dashboard", **({"maximized": "true"} if i == 0 else {}), name=page)
        vps = el(w, "viewpoints")
        for n in boxes:
            el(el(vps, "viewpoint", name=n), "zoom", type="entire-view")
        el(w, "active", id="-1")
        el(w, "simple-id", uuid=uid("win" + page))
    for n in [s.get("name") for s in sheets]:
        w = el(wins, "window", class_="worksheet", hidden="true", name=n)
        cards = el(w, "cards")
        strip = el(el(cards, "edge", name="left"), "strip", size="160")
        for t in ("pages", "filters", "marks"):
            el(strip, "card", type=t)
        top = el(cards, "edge", name="top")
        for t, size in (("columns", "2147483647"), ("rows", "2147483647"), ("title", "31")):
            el(el(top, "strip", size=size), "card", type=t)
        el(w, "simple-id", uuid=uid("win" + n))
    etree.indent(root, "  ")
    for run in root.iter("run"):
        run.tail = None
    for ft in root.iter("formatted-text"):
        ft.text = None
    xml = etree.tostring(root, xml_declaration=True, encoding="utf-8")
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as hyper:
        for src in ALL:
            src.write_extract(hyper, folder)
    target = folder / "out.twbx"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(Path(OUT).stem + ".twb", xml)
        for src in ALL:
            z.write(folder / src.file, f"Data/{src.file}")
    Path(OUT).write_bytes(target.read_bytes())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        build(Path(tmp))
