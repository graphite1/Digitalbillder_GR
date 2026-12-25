"""Invoice triage and monthly summaries. All amounts are integer yen."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import unicodedata

from .ledger import Invoice, ReadError, Snapshot


def _current_month():
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m")


def _period(i, basis):
    return i.invoice_date[:7] if basis == "invoice_date" else i.billing_month


def _scope(s: Snapshot, args):
    month = args.get("month", _current_month())
    basis = args.get("basis", "billing_month")
    code = args.get("project_code")
    if code and any(i.conflicting_project and code in (i.project_code, i.conflicting_project)
                    for i in s.invoices.values()):
        raise ReadError("PROJECT_CONFLICT", "同一請求IDの工事コードが保管履歴と台帳で異なります。"
                        "工事を指定せず全期間のreviewを確認してください。")
    vendor = unicodedata.normalize("NFKC", args.get("vendor", "")).casefold()
    candidates = [i for i in s.invoices.values()
                  if (code is None or code == i.project_code)
                  and vendor in unicodedata.normalize("NFKC", i.vendor).casefold()]
    if code is not None and not any(i.project_code == code for i in s.invoices.values()):
        raise ReadError("PROJECT_NOT_FOUND", "保存済み請求に一致する工事コードがありません。先頭の0を含めて完全一致で指定してください。")
    include_hidden = args.get("include_hidden", False)
    visible = [i for i in candidates if i.visible or include_hidden]
    selected = [i for i in visible if month == "all" or _period(i, basis) == month]
    selected.sort(key=lambda i: (i.invoice_date, i.external_id), reverse=True)
    opposite = "invoice_date" if basis == "billing_month" else "billing_month"
    adjacent = Counter(_period(i, basis) for i in visible
                       if _period(i, opposite) == month and _period(i, basis) != month)
    meta = dict(month=month, basis=basis, project_code=code, include_hidden=include_hidden,
                check_documents=args.get("check_documents", True),
                note="matchedは台帳内の振分照合。添付先頭の工事コード確認状況はdocument_checksに別表示。"
                     "未照合を含むため正式原価や支払額として扱わないでください。",
                hidden_excluded=len(candidates)-len(visible), other_periods=dict(sorted(adjacent.items())),
                available_months=sorted({_period(i, basis) for i in visible}, reverse=True),
                in_scope_count=len(visible), selected_count=len(selected))
    return meta, visible, selected


def document_targets(s, args, monthly):
    _, visible, selected = _scope(s, args)
    if not monthly:
        return selected
    # Include earlier invoices feeding this month's per-project cumulative amounts.
    projects = {i.project_code for i in selected} | {args.get("project_code")}
    basis = args.get("basis", "billing_month")
    month = args.get("month", _current_month())
    earlier = [i for i in visible if i.project_code in projects and _period(i, basis) < month]
    return selected + sorted(earlier, key=lambda i: i.invoice_date, reverse=True)


def _net(rows):
    return sum(i.net for i in rows) if rows and all(i.net is not None for i in rows) else None


def totals(rows):
    matched = [i for i in rows if i.status == "matched"]
    pending = [i for i in rows if i.status != "matched"]
    unallocated = [i for i in pending if i.status == "unallocated"]
    review = [i for i in pending if i.status == "review"]
    differences = Counter(k for i in rows if i.local_comparison for k in i.local_comparison["differences"])
    return dict(invoice_count=len(rows), matched_count=len(matched),
                matched_net_yen=_net(matched), pending_count=len(pending),
                pending_net_yen=None if review else _net(pending),
                unallocated_count=len(unallocated), unallocated_net_yen=_net(unallocated),
                review_count=len(review), local_differences=dict(differences),
                document_checks=dict(Counter(i.document_check for i in rows)),
                missing_net_count=sum(i.net is None for i in rows),
                issues=dict(Counter(f for i in pending for f in i.flags)))


def row(i: Invoice):
    return dict(external_id=i.external_id, project_code=i.project_code, project_name=i.project_name,
                project_visible=i.visible, vendor=i.vendor, invoice_date=i.invoice_date,
                billing_month=i.billing_month, manual_billing_month=i.overridden, source=i.source,
                local_comparison=i.local_comparison, conflicting_project=i.conflicting_project,
                document_check=i.document_check, net_yen=i.net, gross_yen=i.gross, status=i.status,
                allocation_count=len(i.lines), pdf_count=len(i.files), issues=i.flags,
                work_codes=sorted({line["code"] for line in i.lines if line["code"]}))


def _page(items, args):
    offset, limit = args.get("offset", 0), args.get("limit", 25)
    end = offset + limit
    return dict(total_count=len(items), offset=offset, next_offset=end if end < len(items) else None,
                items=items[offset:end])


def list_invoices(s, args):
    scope, _, selected = _scope(s, args)
    status = args.get("status", "all")
    filtered = [i for i in selected if status == "all" or i.status == status
                or (status == "pending" and i.status != "matched")]
    page = _page(filtered, args)
    page["items"] = [row(i) for i in page["items"]]
    return dict(scope=scope, summary_before_status_filter=totals(selected), **page)


def _codes(rows):
    values = defaultdict(lambda: defaultdict(int))
    for i in rows:
        if i.status == "matched":
            for line in i.lines:
                values[line["code"]][i.external_id] += line["net_yen"]
    return values


def review_month(s, args):
    scope, visible, selected = _scope(s, args)
    month, basis = scope["month"], scope["basis"]
    to_date, this_month = defaultdict(list), defaultdict(list)
    for i in visible:
        if _period(i, basis) and _period(i, basis) <= month:
            to_date[i.project_code].append(i)
    for i in selected:
        this_month[i.project_code].append(i)
    # Retain a specifically requested project with a quiet month.
    if args.get("project_code") and visible:
        this_month.setdefault(args["project_code"], [])
    projects = []
    for code, invoices in sorted(this_month.items()):
        previous = to_date[code]
        representative = (invoices or previous or visible)[0]
        now, life = _codes(invoices), _codes(previous)
        names = defaultdict(set)
        for i in previous:
            if i.status == "matched":
                for line in i.lines:
                    names[line["code"]].add(line["name"])
        by_code = [dict(work_code=k, work_names=sorted(names[k]),
                        month_matched_net_yen=sum(now[k].values()) if k in now else None,
                        cumulative_matched_net_yen=sum(life[k].values()), month_count=len(now.get(k, {})))
                   for k in sorted(life)]
        project = dict(project_code=code, project_name=representative.project_name,
                       project_visible=representative.visible, current=totals(invoices),
                       through_month=totals(previous), by_code=by_code)
        if args.get("project_code"):
            periods = defaultdict(list)
            for i in previous:
                periods[_period(i, basis)].append(i)
            project["monthly_history"] = [dict(month=m, **totals(periods[m])) for m in sorted(periods)]
        projects.append(project)
    return dict(scope=scope, saved=dict(local=s.local_count, active_archived=s.archived_count,
                                       overlap=s.overlap_count, distinct=len(s.invoices),
                                       archive_available=s.has_history),
                current=totals(selected), **_page(projects, args),
                note="保存済み請求のみ。matchedは金額と工種の振分を照合済み。pendingは別枠で、要確認を含む合計は空欄。"
                     "支払と施工出来高は不明。請求経路外の費用は含まれず、正式原価・着地は別途確認が必要です。"
                     "同一IDの保管履歴を優先。local_differencesは手元の台帳との相違件数。"
                     "other_periodsはもう一方の月基準だけに該当する件数。")


def get_invoice(s, args):
    i = s.invoices.get(args["external_id"])
    if i is None or (args.get("project_code") is not None and i.project_code != args["project_code"]):
        raise ReadError("NOT_FOUND", "請求書IDと工事コードに一致する請求がありません。")
    return i


def detail(s, args):
    i = get_invoice(s, args)
    # Only earlier matched invoices for this vendor AND project can suggest
    # codes. Keep them separate from saved lines and do not infer new codes.
    examples = defaultdict(list)
    if i.status != "matched" and "source_conflict" not in i.flags and i.invoice_date:
        for prior in sorted(s.invoices.values(), key=lambda x: x.invoice_date, reverse=True):
            if (prior.status != "matched" or prior.invoice_date >= i.invoice_date
                    or (prior.vendor, prior.project_code) != (i.vendor, i.project_code)):
                continue
            for k in sorted({line["code"] for line in prior.lines}):
                examples[k].append(prior.external_id)
    codes = s.active_codes.get(i.project_code, [])
    active = {item["code"] for item in codes}
    hints = [dict(code=k, active_for_project=k in active, invoice_count=len(ids), example_ids=ids[:3])
             for k, ids in sorted(examples.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
    lines = _page(i.lines, args)
    return dict(invoice=row(i), memo=i.memo, allocation_lines=lines, attachments=i.files,
                possible_duplicates=i.similar_ids, historical_candidates=hints[:8],
                project_work_codes=codes if "source_conflict" not in i.flags else [],
                note="金額は保管履歴の振分または手元の台帳値です。local_comparisonは重複IDの比較用で加算不可。"
                     "明細は保存された工種振分です。請求書の品名・数量・単価は添付ページと照合してください。"
                     "過去の候補は同工事・同業者の参考情報です。支払日は確認できません。")
