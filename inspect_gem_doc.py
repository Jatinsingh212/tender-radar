import requests, json, re

s = requests.Session()
s.headers['User-Agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
html = s.get('https://bidplus.gem.gov.in/all-bids').text
m = re.search(r'id="chash"\s+value="([0-9a-f]+)"', html)
token = m.group(1) if m else ''
payload = {
    'page': 1,
    'param': {'searchBid': 'consultancy', 'searchType': 'fullText'},
    'filter': {'bidStatusType': 'ongoing_bids', 'byType': 'all', 'highBidValue': '', 'byEndDate': {'from': '', 'to': ''}, 'sort': 'Bid-Start-Date-Latest'}
}
r = s.post('https://bidplus.gem.gov.in/all-bids-data', data={'payload': json.dumps(payload), 'csrf_bd_gem_nk': token})
docs = r.json().get('response', {}).get('response', {}).get('docs', [])
if docs:
    d = docs[0]
    print("ALL KEYS in GeM doc:")
    for k in sorted(d.keys()):
        val = d[k]
        val_str = str(val)[:80]
        print(f"  {k:35}: {val_str}")
