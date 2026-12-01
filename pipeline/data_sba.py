"""SBA 7(a) loan statistics by state and industry from SBA FOIA loan-level data.
Writes data/sba_loans_states.json and data/sba_loans_industries.json. Usage: python pipeline/data_sba.py [local_csv]"""
import csv, io, json, re, statistics, sys, urllib.request
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36', 'Accept': '*/*'}
PAGE = 'https://data.sba.gov/dataset/7a-504-foia'
POP = 'https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/state/totals/NST-EST2025-ALLDATA.csv'
STATES = {'AL': 'Alabama', 'AK': 'Alaska', 'AZ': 'Arizona', 'AR': 'Arkansas', 'CA': 'California', 'CO': 'Colorado', 'CT': 'Connecticut', 'DE': 'Delaware',
          'DC': 'District of Columbia', 'FL': 'Florida', 'GA': 'Georgia', 'HI': 'Hawaii', 'ID': 'Idaho', 'IL': 'Illinois', 'IN': 'Indiana', 'IA': 'Iowa',
          'KS': 'Kansas', 'KY': 'Kentucky', 'LA': 'Louisiana', 'ME': 'Maine', 'MD': 'Maryland', 'MA': 'Massachusetts', 'MI': 'Michigan', 'MN': 'Minnesota',
          'MS': 'Mississippi', 'MO': 'Missouri', 'MT': 'Montana', 'NE': 'Nebraska', 'NV': 'Nevada', 'NH': 'New Hampshire', 'NJ': 'New Jersey',
          'NM': 'New Mexico', 'NY': 'New York', 'NC': 'North Carolina', 'ND': 'North Dakota', 'OH': 'Ohio', 'OK': 'Oklahoma', 'OR': 'Oregon',
          'PA': 'Pennsylvania', 'RI': 'Rhode Island', 'SC': 'South Carolina', 'SD': 'South Dakota', 'TN': 'Tennessee', 'TX': 'Texas', 'UT': 'Utah',
          'VT': 'Vermont', 'VA': 'Virginia', 'WA': 'Washington', 'WV': 'West Virginia', 'WI': 'Wisconsin', 'WY': 'Wyoming'}


def fetch(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=600)


if len(sys.argv) > 1:
    stream = open(sys.argv[1], encoding='utf-8', errors='replace', newline='')
else:
    html = fetch(PAGE).read().decode('utf-8', 'replace')
    url = sorted(set(re.findall(r'https://[^"]+FOIA_7a_FY2020_Present_asof_\d+\.csv', html)))[-1]
    stream = io.TextIOWrapper(fetch(url), encoding='utf-8', errors='replace', newline='')
pop = {}
for r in csv.DictReader(io.TextIOWrapper(fetch(POP), encoding='latin-1', newline='')):
    if r['SUMLEV'] == '040':
        pop[r['NAME']] = int(r[[k for k in r if k.startswith('POPESTIMATE')][-1]])

loans = []
asof = None
for r in csv.DictReader(stream):
    asof = asof or r['AsOfDate']
    try:
        amt, fy = float(r['GrossApproval']), int(r['ApprovalFY'])
    except ValueError:
        continue
    rate = float(r['InitialInterestRate']) if r['InitialInterestRate'] else None
    loans.append((fy, (r['ProjectState'] or r['BorrState']).strip(), amt, rate, (r['NaicsDescription'] or '').strip(), r['LoanStatus'].strip(),
                  r['BusinessAge'].strip(), r['BankName'].strip()))
d = date.fromisoformat(asof)
FY = d.year if (d.month, d.day) >= (9, 30) else d.year - 1
cur = [l for l in loans if l[0] == FY]
prev = [l for l in loans if l[0] == FY - 1]
cohort = [l for l in loans if FY - 6 <= l[0] <= FY - 4 and l[5] not in ('CANCLD', 'EXEMPT', 'COMMIT')]
money = lambda x: f'${x:,.0f}'
pct = lambda x: f'{x * 100:.1f}%'

st = defaultdict(list)
for l in cur:
    st[l[1]].append(l)
rows = []
for code, name in STATES.items():
    ls = st.get(code, [])
    if not ls:
        continue
    amts = [l[2] for l in ls]
    rates = [l[3] for l in ls if l[3]]
    rows.append(dict(state=name, n=len(ls), per100k=len(ls) / pop.get(name, 1) * 1e5, total=sum(amts), median=statistics.median(amts),
                     rate=statistics.median(rates) if rates else None, small=sum(1 for a in amts if a <= 150000) / len(amts)))
co = defaultdict(lambda: [0, 0])
for l in cohort:
    co[l[6] or 'Unanswered'][0] += 1
    co[l[6] or 'Unanswered'][1] += l[5] == 'CHGOFF'
age = {k: v[1] / v[0] for k, v in co.items() if v[0] >= 500}
coh_all = sum(1 for l in cohort if l[5] == 'CHGOFF') / max(len(cohort), 1)
lenders = Counter(l[7] for l in cur).most_common(5)
by = sorted(rows, key=lambda r: -r['per100k'])
new_key = next((k for k in age if k.lower().startswith('new business')), None)
ex_key = next((k for k in age if k.lower().startswith('existing')), None)
findings = [
    f"SBA approved {len(cur):,} 7(a) loans worth {money(sum(l[2] for l in cur) / 1e9)}B in fiscal {FY}, "
    f"{'up' if len(cur) > len(prev) else 'down'} from {len(prev):,} loans in fiscal {FY - 1}.",
    f"The typical (median) 7(a) loan was {money(statistics.median([l[2] for l in cur]))}, and the median starting interest rate was "
    f"{statistics.median([l[3] for l in cur if l[3]]):.2f}%.",
    'Most SBA lending per resident: ' + ', '.join(r['state'] + ' (' + str(round(r['per100k'])) + ' loans per 100k)' for r in by[:3]) + '.',
    f"Of 7(a) loans approved in fiscal {FY - 6} to {FY - 4}, {pct(coh_all)} have been charged off (written off as unpaid) so far."
    + (f" New businesses (2 years old or less) defaulted at {pct(age[new_key])}, versus {pct(age[ex_key])} for established businesses." if new_key and ex_key else ''),
    f"Most active 7(a) lenders in fiscal {FY} by loan count: {', '.join(n.title() for n, _ in lenders[:3])}.",
]
src = {'source': 'U.S. Small Business Administration 7(a) FOIA loan data', 'source_url': PAGE,
       'as_of': f'Fiscal {FY} loans, SBA data as of {asof}, retrieved {date.today().isoformat()}'}
states_out = {
    'title': f'SBA 7(a) Loans by State, Fiscal {FY}', **src, 'findings': findings,
    'bars': {'title': f'SBA 7(a) loans per 100,000 residents, fiscal {FY}', 'items': [{'label': r['state'], 'value': round(r['per100k'], 1), 'display': f"{r['per100k']:.0f}"} for r in by[:12]]},
    'note': (f'Fiscal {FY} runs Oct 1, {FY - 1} to Sep 30, {FY}. State = project state where reported, else borrower state. Per-100k uses Census Bureau population estimates. '
             'Median rate is the initial interest rate at approval. Small loans = $150,000 or less.'),
    'search_placeholder': 'Search your state…',
    'columns': [{'key': 'state', 'label': 'State', 'primary': True}, {'key': 'n', 'label': 'Loans'}, {'key': 'per100k', 'label': 'Per 100k residents'},
                {'key': 'total', 'label': 'Total approved'}, {'key': 'median', 'label': 'Median loan'}, {'key': 'rate', 'label': 'Median rate'},
                {'key': 'small', 'label': 'Loans ≤ $150k'}],
    'rows': [{'state': r['state'], 'n': f"{r['n']:,}", 'per100k': f"{r['per100k']:.1f}", 'total': f"${r['total'] / 1e6:,.1f}M", 'median': money(r['median']),
              'rate': f"{r['rate']:.2f}%" if r['rate'] else '', 'small': pct(r['small'])} for r in rows],
}
ind = defaultdict(list)
for l in cur:
    if l[4]:
        ind[l[4]].append(l)
coh_ind = defaultdict(lambda: [0, 0])
for l in cohort:
    if l[4]:
        coh_ind[l[4]][0] += 1
        coh_ind[l[4]][1] += l[5] == 'CHGOFF'
irows = []
for name, ls in sorted(ind.items(), key=lambda kv: -len(kv[1])):
    if len(ls) < 150:
        continue
    c = coh_ind.get(name, [0, 0])
    irows.append({'industry': name, 'n': f'{len(ls):,}', 'median': money(statistics.median([l[2] for l in ls])),
                  'rate': f"{statistics.median([l[3] for l in ls if l[3]]):.2f}%", 'co': pct(c[1] / c[0]) if c[0] >= 150 else 'n/a'})
ind_out = {
    'title': f'SBA 7(a) Loans by Industry, Fiscal {FY}', **src, 'findings': [],
    'note': (f'Industries with at least 150 loans in fiscal {FY}, by NAICS description. Charge-off rate = share of loans approved in fiscal {FY - 6} to {FY - 4} '
             'that were charged off by the data date ("n/a" where fewer than 150 loans in that cohort). Loans from that period include pandemic-era approvals.'),
    'search_placeholder': 'Search an industry…',
    'columns': [{'key': 'industry', 'label': 'Industry', 'primary': True, 'wide': True}, {'key': 'n', 'label': f'Loans FY{FY}'},
                {'key': 'median', 'label': 'Median loan'}, {'key': 'rate', 'label': 'Median rate'}, {'key': 'co', 'label': 'Charge-off rate'}],
    'rows': irows,
}
Path('data/sba_loans_states.json').write_text(json.dumps(states_out, indent=1, ensure_ascii=False), encoding='utf-8')
Path('data/sba_loans_industries.json').write_text(json.dumps(ind_out, indent=1, ensure_ascii=False), encoding='utf-8')
print('\n'.join(findings))
print(len(rows), 'states;', len(irows), 'industries; business age default rates:', {k: pct(v) for k, v in age.items()})
