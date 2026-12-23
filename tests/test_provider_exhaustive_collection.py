import json
from pathlib import Path
from urllib.error import HTTPError
import pytest
from tools import provider_exhaustive_collection as p

def operation(path='/stocks'):
    return dict(id='twelve:get:'+path,provider='twelve',path=path,method='GET',parameters=[])

def test_missing_key_is_a_blocker_not_success(tmp_path):
    result=p.cycle(tmp_path,[operation()],{},run_id='one',request_budget=2)
    assert result['providers']['twelve']['status']=='BLOCKED_MISSING_CREDENTIAL'
    assert result['requests']==0

def test_pagination_resumes_and_accounts_for_every_discovered_asset(tmp_path):
    seen=[]
    def fetch(provider,path,params,key):
        seen.append(params.copy())
        if 'page' not in params:
            return {'status':'ok','data':[{'symbol':'AA','exchange':'X'},{'symbol':'BB','exchange':'X'}], 'meta':{'current_page':1,'total_pages':2}}
        return {'status':'ok','data':[{'symbol':'CC','exchange':'Y'}], 'meta':{'current_page':2,'total_pages':2}}
    first=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='one',request_budget=1,fetch=fetch)
    assert first['catalog']['assets']==2
    second=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='two',request_budget=1,fetch=fetch)
    assert seen[-1]['page']==2
    assert second['catalog']['assets']==3
    assert second['catalog']['pending_pages']==0

def test_pagination_cannot_exfiltrate_key_to_other_host():
    with pytest.raises(ValueError):
        p.next_page('massive',{'next_url':'https://attacker.example/steal?apiKey=fixture'},{})

def test_rate_limit_does_not_lose_page_or_leak_error(tmp_path):
    def fail(*a):
        raise HTTPError('https://secret.example?apikey=fixture',429,'fixture-key',{},None)
    result=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='one',request_budget=5,fetch=fail)
    assert result['requests']==1
    assert result['catalog']['pending_pages']==1
    assert 'fixture' not in json.dumps(result)

def test_denied_endpoint_is_recorded_without_repeated_hammering(tmp_path):
    calls=[]
    def deny(*a):
        calls.append(1)
        return {'status':'error','code':403,'message':'fixture-secret'}
    one=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='one',request_budget=5,fetch=deny)
    two=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='two',request_budget=5,fetch=deny)
    assert len(calls)==1
    assert two['catalog']['denied_operations']==1
    assert 'fixture-secret' not in json.dumps(one)

def test_databento_is_never_admitted(tmp_path):
    with pytest.raises(ValueError):
        p.cycle(tmp_path,[dict(operation(),provider='databento',id='databento:get:/x')],{},run_id='one')

def test_asset_endpoint_expands_across_entire_discovered_catalog(tmp_path):
    calls=[]
    ops=[operation(),dict(operation('/time_series'),parameters=[dict(name='symbol',location='query',required=True,example=None)])]
    def fetch(provider,path,params,key):
        calls.append((path,params.copy()))
        if path=='/stocks':return {'status':'ok','data':[{'symbol':'AA'},{'symbol':'BB'},{'symbol':'CC'}]}
        return {'status':'ok','values':[{'datetime':'2026-10-06','close':'100'},{'datetime':'2026-10-05','close':'99'}]}
    result=p.cycle(tmp_path,ops,{'TWELVE_DATA_API_KEY':'fixture'},run_id='one',request_budget=8,fetch=fetch)
    symbols={params['symbol'] for path,params in calls if path=='/time_series'}
    assert symbols=={'AA','BB','CC'}
    assert result['catalog']['asset_datasets_collected']==3

def test_non_read_operation_and_unresolved_parameter_remain_visible(tmp_path):
    ops=[dict(operation('/trade'),method='POST'),dict(operation('/x/{unknown}'),parameters=[dict(name='unknown',location='path',required=True,example=None)])]
    result=p.cycle(tmp_path,ops,{'TWELVE_DATA_API_KEY':'fixture'},run_id='one')
    assert result['requests']==0
    assert result['catalog']['unresolved_operations']==2

def test_full_vendor_payload_is_authenticated_encrypted_with_existing_provider_key(tmp_path):
    pytest.importorskip('cryptography')
    from tools.provider_archive import decrypt
    data={'data':[{'symbol':'AA','licensed_price':123.456}]}
    status=p.archive(tmp_path,'run','twelve','1-0',data,{},'fixture')
    assert status=='ENCRYPTED_AES256_GCM'
    file=next(tmp_path.rglob('*.enc'))
    assert b'licensed_price' not in file.read_bytes()
    assert decrypt(file.read_bytes(),'twelve','run','1-0',{'TWELVE_DATA_API_KEY':'fixture'})==data
    from cryptography.exceptions import InvalidTag
    with pytest.raises(InvalidTag):
        decrypt(file.read_bytes(),'twelve','wrong-run','1-0',{'TWELVE_DATA_API_KEY':'fixture'})


def test_encrypted_checkpoint_recovers_after_cache_eviction(tmp_path):
    import shutil
    def fetch(*args):return {'data':[{'symbol':'AA'},{'symbol':'BB'}], 'meta':{'current_page':1,'total_pages':2}}
    env={'TWELVE_DATA_API_KEY':'fixture'}
    first=p.cycle(tmp_path,[operation()],env,run_id='one',request_budget=1,fetch=fetch)
    assert first['checkpoint_status']=='ENCRYPTED_AES256_GCM'
    shutil.rmtree(tmp_path/'.provider_collection_cache')
    seen=[]
    def finish(provider,path,params,key):
        seen.append(params);return {'data':[{'symbol':'CC'}]}
    second=p.cycle(tmp_path,[operation()],env,run_id='two',request_budget=1,fetch=finish)
    assert seen[0]['page']==2
    assert second['catalog']['assets']==3

def test_research_features_are_order_independent_and_reject_nan():
    records=[{'close':'10'},{'close':'20'},{'close':'nan'}]
    assert p.research_features(records)==p.research_features(list(reversed(records)))
    assert p.research_features(records)['close']==dict(samples=2,mean=15,minimum=10,maximum=20,standard_deviation=5)


def test_verified_operations_are_exact_current_substantive_successes(tmp_path):
    ops=[operation('/filled'),operation('/empty'),operation('/denied'),operation('/unattempted')]
    seen=[]
    def fetch(provider,path,params,key):
        seen.append(path)
        if path=='/filled':
            return {'data':[{'close':123.456,'licensed_marker':'not-public'}],
                    'operation':'twelve:get:/unattempted'}
        if path=='/empty':return {'status':'ok','data':[]}
        raise HTTPError('https://api.twelvedata.com/denied',403,'fixture-secret',{},None)
    result=p.cycle(tmp_path,ops,{'TWELVE_DATA_API_KEY':'fixture'},run_id='operation-proof',request_budget=3,fetch=fetch)
    entry=result['providers']['twelve']
    assert seen==['/filled','/empty','/denied']
    assert entry['verified_operations']==['twelve:get:/filled']
    assert entry['substantive_work_performed'] is True
    assert entry['blocked'][0]['operation']=='twelve:get:/denied'
    assert 'not-public' not in json.dumps(result) and 'fixture-secret' not in json.dumps(result)
    assert result['execution_authorized'] is False and result['raw_payloads_public'] is False
    latest=json.loads((tmp_path/p.ROOT/'latest'/'twelve.json').read_text())
    assert latest['providers']['twelve']['verified_operations']==entry['verified_operations']


@pytest.mark.parametrize('data',[
    {}, {'status':'ok'}, {'data':[]}, {'data':[{}]}, {'data':[{'close':None}]},
    {'data':['']}, {'data':{'status':'ok'}}, {'data':[{'symbol':'  '}]},
    {'data':[{'close':float('nan')}]}, {'data':[{'close':float('inf')}]},
])
def test_http_success_without_substantive_rows_verifies_no_operation(tmp_path,data):
    result=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='empty-proof',
                   request_budget=1,fetch=lambda *args:data)
    assert result['providers']['twelve']['verified_operations']==[]


def test_verified_operations_are_sorted_unique_and_do_not_reuse_prior_receipts(tmp_path):
    ops=[operation('/z'),operation('/a')]
    def fetch(provider,path,params,key):
        data={'data':[{'close':0}]}
        if path=='/z' and 'page' not in params:
            data['meta']={'current_page':1,'total_pages':2}
        return data
    first=p.cycle(tmp_path,ops,{'TWELVE_DATA_API_KEY':'fixture'},run_id='sorted-proof',request_budget=3,fetch=fetch)
    assert first['providers']['twelve']['verified_operations']==['twelve:get:/a','twelve:get:/z']
    second=p.cycle(tmp_path,ops,{'TWELVE_DATA_API_KEY':'fixture'},run_id='no-ready-proof',request_budget=1,
                   fetch=lambda *args:pytest.fail('completed jobs must remain idle'))
    assert second['providers']['twelve']['status']=='NO_READY_JOBS'
    assert second['providers']['twelve']['verified_operations']==[]


def test_later_operation_denial_prevents_qualification_despite_prior_page_success(tmp_path):
    def fetch(provider,path,params,key):
        if 'page' not in params:
            return {'data':[{'close':10}], 'meta':{'current_page':1,'total_pages':2}}
        return {'status':'error','code':403,'message':'fixture-secret'}
    result=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='mixed-proof',request_budget=2,fetch=fetch)
    entry=result['providers']['twelve']
    assert entry['collected_rows']==1
    assert entry['substantive_work_performed'] is True
    assert entry['blocked'][0]['operation']==operation()['id']
    assert entry['verified_operations']==[]


def test_missing_credentials_and_non_read_operations_verify_nothing(tmp_path):
    missing=p.cycle(tmp_path,[operation()],{},run_id='missing-proof',request_budget=1)
    assert missing['providers']['twelve']['verified_operations']==[]
    assert missing['providers']['twelve']['substantive_work_performed'] is False
    nonread=p.cycle(tmp_path/'nonread',[dict(operation('/orders'),method='POST')],{'TWELVE_DATA_API_KEY':'fixture'},
                    run_id='nonread-proof',request_budget=1,fetch=lambda *args:pytest.fail('no non-GET requests'))
    assert nonread['providers']['twelve']['verified_operations']==[]
    assert nonread['requests']==0


@pytest.mark.parametrize('value',[
    {'payload':[]}, [None], {'payload':{'empty':{},'missing':None,'blank':'  '}},
    {'payload':[float('nan'), {'missing':None}, float('inf')]},
])
def test_nested_empty_or_nonfinite_content_does_not_verify_operation(tmp_path,value):
    result=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='nested-empty',
                   request_budget=1,fetch=lambda *args:{'data':[{'nested':value}]})
    assert result['providers']['twelve']['verified_operations']==[]


@pytest.mark.parametrize('value',[{'payload':[0]}, {'payload':[False]}, {'payload':{'flag':True}}])
def test_populated_nested_zero_and_boolean_leaves_verify_operation(tmp_path,value):
    result=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='nested-value',
                   request_budget=1,fetch=lambda *args:{'data':[{'nested':value}]})
    assert result['providers']['twelve']['verified_operations']==[operation()['id']]


def test_content_beyond_depth_bound_is_unverified(tmp_path):
    value=0
    for _ in range(100):value={'nested':value}
    result=p.cycle(tmp_path,[operation()],{'TWELVE_DATA_API_KEY':'fixture'},run_id='nested-depth',
                   request_budget=1,fetch=lambda *args:{'data':[value]})
    assert result['providers']['twelve']['verified_operations']==[]


def collect_bybit_candles(root,path,candles,*,ret_code=0):
    catalog_path='/v5/market/instruments-info'
    category=dict(name='category',location='query',required=True,example='linear')
    catalog=dict(id='bybit:get:'+catalog_path+':linear',provider='bybit',path=catalog_path,
                 method='GET',parameters=[category])
    operation=dict(id='bybit:get:'+path+':linear',provider='bybit',path=path,method='GET',
                   parameters=[category,dict(name='symbol',location='query',required=True,example=None),
                               dict(name='interval',location='query',required=True,example='60')])
    def fetch(provider,requested_path,params,key):
        assert provider=='bybit' and key==''
        if requested_path==catalog_path:
            return dict(retCode=0,retMsg='OK',result=dict(category='linear',
                        list=[dict(symbol='BTCUSDT')],nextPageCursor=''),retExtInfo={},time=1670608800000)
        assert requested_path==path
        assert params==dict(category='linear',symbol='BTCUSDT',interval='60')
        return dict(retCode=ret_code,retMsg='OK' if not ret_code else 'fixture-error',
                    result=dict(category='linear',symbol='BTCUSDT',list=candles),retExtInfo={},time=1670608800000)
    result=p.cycle(root,[catalog,operation],{},run_id='bybit-candles',request_budget=2,fetch=fetch)
    return result,operation['id']


@pytest.mark.parametrize('path',[
    '/v5/market/kline','/v5/market/mark-price-kline',
    '/v5/market/index-price-kline','/v5/market/premium-index-price-kline',
])
def test_documented_bybit_candles_reach_receipts_and_research_features(tmp_path,path):
    # Schema: https://bybit-exchange.github.io/docs/v5/market/kline and the
    # mark-kline, index-kline and premium-index-kline response tables.
    candles=[['1670608800000','90','120','80','100'],
             ['1670605200000','110','140','100','120']]
    expected_features={'close':dict(samples=2,mean=110,minimum=100,maximum=120,standard_deviation=10)}
    if path=='/v5/market/kline':
        candles[0]+=['2','200'];candles[1]+=['4','480']
        expected_features['volume']=dict(samples=2,mean=3,minimum=2,maximum=4,standard_deviation=1)
    result,opid=collect_bybit_candles(tmp_path,path,candles)
    entry=result['providers']['bybit']
    assert result['requests']==2 and entry['collected_rows']==3
    assert entry['verified_operations']==sorted(['bybit:get:/v5/market/instruments-info:linear',opid])
    assert entry['research_features']==[dict(operation=opid,features=expected_features)]
    db=p.database(tmp_path)
    assert db.execute('SELECT receipts.rows FROM receipts JOIN jobs ON jobs.id=receipts.job WHERE jobs.path=?',
                      (path,)).fetchall()==[(2,)]
    db.close()
    latest=json.loads((tmp_path/p.ROOT/'latest'/'bybit.json').read_text())
    assert latest['providers']['bybit']['research_features']==entry['research_features']
    assert result['raw_payloads_public'] is False and result['execution_authorized'] is False
    assert '1670608800000' not in json.dumps(result)


@pytest.mark.parametrize('bad_row',[
    [], ['1670608800000','90','120'],
    ['1670608800000','90','120','80','100','2','200','extra'],
    ['1670608800000','90','120','80',None,'2','200'],
    ['1670608800000','90','120','80',100,'2','200'],
    ['1670608800000','90','120','80','nan','2','200'],
    ['1670608800000','90','120','80','inf','2','200'],
    ['1670608800000','90','120','80','not-a-price','2','200'],
    ['not-a-timestamp','90','120','80','100','2','200'],
    ['1670608800000','90','120','80',{'price':'100'},'2','200'],
    {'close':'100'}, 'unrecognized-row',
])
def test_malformed_bybit_candle_page_cannot_partially_qualify(tmp_path,bad_row):
    good_row=['1670608800000','90','120','80','100','2','200']
    result,opid=collect_bybit_candles(tmp_path,'/v5/market/kline',[good_row,bad_row])
    entry=result['providers']['bybit']
    assert entry['verified_operations']==['bybit:get:/v5/market/instruments-info:linear']
    assert entry['research_features']==[] and entry['collected_rows']==1
    assert entry['blocked']==[dict(operation=opid,asset_specific=True,failure_code='UNSUPPORTED_RESPONSE_FORMAT')]


def test_empty_bybit_candles_do_not_verify_the_candle_operation(tmp_path):
    result,opid=collect_bybit_candles(tmp_path,'/v5/market/kline',[])
    entry=result['providers']['bybit']
    assert opid not in entry['verified_operations']
    assert entry['research_features']==[] and entry['blocked']==[]


def test_bybit_provider_error_is_checked_before_candle_decoding(tmp_path):
    result,opid=collect_bybit_candles(tmp_path,'/v5/market/kline',
                  [['1670608800000','90','120','80','100','2','200']],ret_code=403)
    entry=result['providers']['bybit']
    assert opid not in entry['verified_operations']
    assert entry['research_features']==[] and entry['collected_rows']==1
    assert entry['blocked']==[dict(operation=opid,asset_specific=True,failure_code='403')]


@pytest.mark.parametrize('provider,path',[
    ('twelve','/v5/market/kline'),('bybit','/v5/market/orderbook'),('bybit','/unknown-kline'),
])
def test_array_rows_without_a_documented_provider_operation_are_not_admitted(tmp_path,provider,path):
    op=dict(id=provider+':get:'+path,provider=provider,path=path,method='GET',parameters=[])
    payload=dict(result=dict(list=[['1670608800000','90','120','80','100','2','200']]))
    result=p.cycle(tmp_path,[op],{'TWELVE_DATA_API_KEY':'fixture'},run_id='unrecognized-array',
                   request_budget=1,fetch=lambda *args:payload)
    entry=result['providers'][provider]
    assert entry['collected_rows']==0 and entry['verified_operations']==[]
    assert entry['research_features']==[]


@pytest.mark.parametrize('name',['exchange','exchange_code','exchangeCode','EXCHANGE_CODE','EXCHANGE'])
def test_exchange_binding_uses_entity_identity_or_instrument_exchange(name):
    op=dict(id='eodhd:get:/exchange/{'+name+'}',provider='eodhd',path='/exchange/{'+name+'}',method='GET',
            parameters=[dict(name=name,location='path',required=True,example='STALE')])
    instrument=dict(symbol='AAPL',exchange='NASDAQ',entity_kind='instrument')
    exchange=dict(symbol='NYSE',identifier='NYSE',exchange='Display name',entity_kind='exchange')
    assert p.bind(op,instrument)==('/exchange/NASDAQ',{},[])
    assert p.bind(op,exchange)==('/exchange/NYSE',{},[])
    assert p.compatible(op,exchange) is True
    assert p.compatible(op,instrument) is False


@pytest.mark.parametrize('exchange',[None,'','  '])
def test_missing_instrument_exchange_does_not_fall_back_to_symbol_or_example(exchange):
    op=dict(id='fmp:get:/exchange-market-hours',provider='fmp',path='/exchange-market-hours',method='GET',
            parameters=[dict(name='exchange',location='query',required=True,example='NASDAQ')])
    path,params,missing=p.bind(op,dict(symbol='AAPL',exchange=exchange,entity_kind='instrument'))
    assert path=='/exchange-market-hours' and params=={}
    assert missing==['exchange']


def test_symbol_and_exchange_operation_still_uses_an_instrument():
    op=dict(operation('/time_series'),parameters=[
        dict(name='symbol',location='query',required=True,example=None),
        dict(name='exchange',location='query',required=False,example=None)])
    asset=dict(symbol='AAPL',exchange='NASDAQ',entity_kind='instrument',market='stocks')
    assert p.compatible(op,asset) is True
    assert p.compatible(op,dict(symbol='NASDAQ',entity_kind='exchange')) is False
    assert p.bind(op,asset)==('/time_series',dict(symbol='AAPL',exchange='NASDAQ'),[])


def test_fmp_exchange_catalog_drives_exchange_jobs_without_stock_symbol_fanout(tmp_path):
    def op(path,parameters=()):
        return dict(id='fmp:get:'+path,provider='fmp',path=path,method='GET',parameters=list(parameters))
    operations=[op('/stock-list'),op('/available-exchanges'),
                op('/exchange-market-hours',[dict(name='exchange',location='query',required=True,example='NASDAQ')]),
                op('/quote',[dict(name='symbol',location='query',required=True,example='AAPL')])]
    seen=[]
    def fetch(provider,path,params,key):
        seen.append((path,params.copy()))
        if path=='/stock-list':return [dict(symbol='AAPL',exchange='NASDAQ'),dict(symbol='MSFT',exchange='NASDAQ')]
        if path=='/available-exchanges':
            # https://site.financialmodelingprep.com/developer/docs/stable/available-exchanges
            return [dict(exchange='NASDAQ',name='Nasdaq'),dict(exchange='NYSE',name='New York'),
                    dict(exchange='NASDAQ',name='Nasdaq')]
        if path=='/exchange-market-hours':return [dict(exchange=params['exchange'],isMarketOpen=True)]
        assert path=='/quote'
        return [dict(symbol=params['symbol'],price=100)]
    result=p.cycle(tmp_path,operations,{'FMP_API_KEY':'fixture'},run_id='exchange-catalog',request_budget=8,fetch=fetch)
    assert [params for path,params in seen if path=='/exchange-market-hours']==[
        dict(exchange='NASDAQ'),dict(exchange='NYSE')]
    assert [params for path,params in seen if path=='/quote']==[dict(symbol='AAPL'),dict(symbol='MSFT')]
    assert result['requests']==6 and result['catalog']['assets']==4
    assert result['catalog']['asset_datasets_collected']==4


def test_pending_cached_instrument_exchange_job_is_blocked_without_rewriting_history(tmp_path,monkeypatch):
    monkeypatch.setattr(p.time,'time',lambda:1000000.0)
    op=dict(id='fmp:get:/exchange-market-hours',provider='fmp',path='/exchange-market-hours',method='GET',
            parameters=[dict(name='exchange',location='query',required=True,example='NASDAQ')])
    db=p.database(tmp_path);p.seed(db,[op])
    for index,(symbol,status) in enumerate([('AAPL','PENDING'),('MSFT','DENIED'),('IBM','COLLECTED')],1):
        asset=dict(symbol=symbol,exchange='NASDAQ',entity_kind='instrument')
        db.execute('INSERT INTO assets(id,provider,identity,descriptor) VALUES(?,?,?,?)',
                   (index,'fmp',symbol,json.dumps(asset)))
        params=json.dumps(dict(exchange=symbol))
        db.execute('INSERT INTO jobs(id,operation,asset,path,params,status,last_attempt,pages,initial_path,initial_params) VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (index,op['id'],index,op['path'],params,status,1000000,2,op['path'],params))
        db.execute('INSERT INTO receipts VALUES(?,?,?,?)',(index,999999,'historical-'+status,7))
    exchange=dict(symbol='NASDAQ',identifier='NASDAQ',entity_kind='exchange')
    db.execute('INSERT INTO assets(id,provider,identity,descriptor) VALUES(?,?,?,?)',
               (4,'fmp','NASDAQ',json.dumps(exchange)))
    db.commit();db.close()
    seen=[]
    def fetch(provider,path,params,key):
        seen.append(params.copy())
        return [dict(exchange=params['exchange'],isMarketOpen=True)]
    result=p.cycle(tmp_path,[op],{'FMP_API_KEY':'fixture'},run_id='cached-exchanges',request_budget=2,fetch=fetch)
    assert seen==[dict(exchange='NASDAQ')]
    assert result['requests']==1
    assert result['providers']['fmp']['blocked']==[
        dict(operation=op['id'],asset_specific=True,failure_code='CACHED_EXCHANGE_BINDING_BLOCKED')]
    assert result['providers']['fmp']['verified_operations']==[]
    db=p.database(tmp_path)
    assert db.execute('SELECT status,pages,params,initial_params,last_attempt FROM jobs WHERE id=1').fetchone()==(
        'PARAMETER_BINDING_BLOCKED',2,'{"exchange": "AAPL"}','{"exchange": "AAPL"}',1000000)
    assert db.execute('SELECT id,status FROM jobs WHERE id IN (2,3) ORDER BY id').fetchall()==[(2,'DENIED'),(3,'COLLECTED')]
    assert db.execute('SELECT job,at,sha,rows FROM receipts WHERE job IN (1,2,3) ORDER BY job').fetchall()==[
        (1,999999,'historical-PENDING',7),(2,999999,'historical-DENIED',7),(3,999999,'historical-COLLECTED',7)]
    db.close()


@pytest.mark.parametrize('provider,path,parameter,stored_path,stored_params',[
    ('fmp','/exchange-market-hours',dict(name='exchange',location='query',required=True,example='NASDAQ'),
     '/exchange-market-hours',dict(exchange='AAPL')),
    ('eodhd','/exchange-symbol-list/{exchangeCode}',dict(name='exchangeCode',location='path',required=True,example=None),
     '/exchange-symbol-list/AAPL',{}),
])
def test_cached_exchange_binding_must_match_the_current_exchange_identity(
        tmp_path,provider,path,parameter,stored_path,stored_params):
    op=dict(id=provider+':get:'+path,provider=provider,path=path,method='GET',parameters=[parameter])
    db=p.database(tmp_path);p.seed(db,[op])
    asset=dict(symbol='NASDAQ',identifier='NASDAQ',entity_kind='exchange')
    db.execute('INSERT INTO assets(id,provider,identity,descriptor) VALUES(?,?,?,?)',
               (1,provider,'NASDAQ',json.dumps(asset)))
    db.execute('INSERT INTO jobs(operation,asset,path,params,status) VALUES(?,?,?,?,?)',
               (op['id'],1,stored_path,json.dumps(stored_params),'PENDING'))
    db.commit();db.close()
    seen=[]
    result=p.cycle(tmp_path,[op],{'FMP_API_KEY':'fixture','EODHD_API_TOKEN':'fixture'},run_id='stale-identity',
                   request_budget=1,fetch=lambda *args:seen.append(args) or [])
    assert seen==[] and result['requests']==0
    assert result['providers'][provider]['blocked']==[
        dict(operation=op['id'],asset_specific=True,failure_code='CACHED_EXCHANGE_BINDING_BLOCKED')]


def test_valid_cached_exchange_binding_retains_its_pending_page(tmp_path):
    op=dict(id='fmp:get:/exchange-market-hours',provider='fmp',path='/exchange-market-hours',method='GET',
            parameters=[dict(name='exchange',location='query',required=True,example='NASDAQ')])
    db=p.database(tmp_path);p.seed(db,[op])
    asset=dict(symbol='NASDAQ',identifier='NASDAQ',entity_kind='exchange')
    db.execute('INSERT INTO assets(id,provider,identity,descriptor) VALUES(?,?,?,?)',
               (1,'fmp','NASDAQ',json.dumps(asset)))
    params=dict(exchange='NASDAQ',page=2,cursor='fixture-cursor')
    db.execute('INSERT INTO jobs(operation,asset,path,params,status,pages,initial_path,initial_params) VALUES(?,?,?,?,?,?,?,?)',
               (op['id'],1,op['path'],json.dumps(params),'PENDING',1,op['path'],json.dumps(dict(exchange='NASDAQ'))))
    db.commit();db.close()
    seen=[]
    def fetch(provider,path,params,key):
        seen.append(params.copy());return [dict(exchange='NASDAQ',isMarketOpen=True)]
    result=p.cycle(tmp_path,[op],{'FMP_API_KEY':'fixture'},run_id='valid-cached-exchange',request_budget=1,fetch=fetch)
    assert seen==[dict(exchange='NASDAQ',page=2,cursor='fixture-cursor')]
    assert result['providers']['fmp']['blocked']==[]
    assert result['providers']['fmp']['verified_operations']==[op['id']]
    db=p.database(tmp_path)
    assert db.execute('SELECT pages,initial_params FROM jobs').fetchone()==(2,'{"exchange": "NASDAQ"}')
    db.close()


@pytest.mark.parametrize('path',[
    '/v5/market/kline','/v5/market/mark-price-kline',
    '/v5/market/index-price-kline','/v5/market/premium-index-price-kline',
])
def test_bybit_inverted_ohlc_does_not_qualify_any_candle_family(tmp_path,path):
    candle=['1670608800000','90','70','80','100']
    if path=='/v5/market/kline':candle+=['2','200']
    result,opid=collect_bybit_candles(tmp_path,path,[candle])
    entry=result['providers']['bybit']
    assert opid not in entry['verified_operations'] and entry['research_features']==[]
    assert entry['blocked']==[dict(operation=opid,asset_specific=True,failure_code='UNSUPPORTED_RESPONSE_FORMAT')]


@pytest.mark.parametrize('candle',[
    ['1670608800000','90','120','95','100','2','200'],
    ['1670608800000','90','120','80','130','2','200'],
    ['1670608800000','90','120','80','100','-2','200'],
    ['1670608800000','90','120','80','100','2','-200'],
])
def test_bybit_trade_candles_require_ohlc_geometry_and_nonnegative_activity(tmp_path,candle):
    result,opid=collect_bybit_candles(tmp_path,'/v5/market/kline',[candle])
    entry=result['providers']['bybit']
    assert opid not in entry['verified_operations'] and entry['research_features']==[]
    assert entry['blocked']==[dict(operation=opid,asset_specific=True,failure_code='UNSUPPORTED_RESPONSE_FORMAT')]


@pytest.mark.parametrize('path',[
    '/v5/market/kline','/v5/market/mark-price-kline','/v5/market/index-price-kline',
])
@pytest.mark.parametrize('price',['-1','0'])
def test_bybit_price_candles_require_positive_prices(tmp_path,path,price):
    candle=['1670608800000',price,price,price,price]
    if path=='/v5/market/kline':candle+=['0','0']
    result,opid=collect_bybit_candles(tmp_path,path,[candle])
    assert opid not in result['providers']['bybit']['verified_operations']
    assert result['providers']['bybit']['collected_rows']==1


def test_bybit_premium_index_retains_signed_and_zero_ohlc(tmp_path):
    candles=[['1670608800000','-0.02','-0.01','-0.03','-0.02'],
             ['1670605200000','0','0','0','0']]
    result,opid=collect_bybit_candles(tmp_path,'/v5/market/premium-index-price-kline',candles)
    entry=result['providers']['bybit']
    assert opid in entry['verified_operations'] and entry['blocked']==[]
    assert entry['research_features']==[dict(operation=opid,features={
        'close':dict(samples=2,mean=-0.01,minimum=-0.02,maximum=0,standard_deviation=0.01)})]


@pytest.mark.parametrize('path,exchange_name',[
    ('/bulk-fundamentals/{EXCHANGE}','EXCHANGE'),
    ('/eod-bulk-last-day/{exchange}','exchange'),
    ('/v1.1/bulk-fundamentals/{EXCHANGE}','EXCHANGE'),
])
def test_required_exchange_with_optional_symbols_runs_once_per_exchange(tmp_path,path,exchange_name):
    # Identity-relevant parameters from the pinned EODHD catalog: an optional
    # symbol filter must not turn a required exchange operation into per-stock work.
    op=dict(id='eodhd:get:'+path,provider='eodhd',path=path,method='GET',tags=['Fundamentals'],parameters=[
        dict(name=exchange_name,location='path',required=True,example=None),
        dict(name='symbols',location='query',required=False,example=None)])
    exchange=dict(symbol='US',identifier='US',entity_kind='exchange',market='exchanges-list')
    instrument=dict(symbol='AAPL',exchange='US',entity_kind='instrument',market='stocks')
    assert p.compatible(op,exchange) is True
    assert p.compatible(op,instrument) is False
    expected_path=path.replace('{'+exchange_name+'}','US')
    assert p.bind(op,exchange)==(expected_path,{},[])
    db=p.database(tmp_path)
    for index,asset in enumerate([exchange,instrument,dict(instrument,symbol='MSFT')],1):
        db.execute('INSERT INTO assets(id,provider,identity,descriptor) VALUES(?,?,?,?)',
                   (index,'eodhd',asset['symbol'],json.dumps(asset)))
    db.commit();db.close()
    seen=[]
    result=p.cycle(tmp_path,[op],{'EODHD_API_TOKEN':'fixture'},run_id='exchange-bulk',request_budget=3,
                   fetch=lambda provider,path,params,key:seen.append((path,params.copy())) or [dict(code='AAPL')])
    assert seen==[(expected_path,{})] and result['requests']==1


@pytest.mark.parametrize('path',['/earnings_calendar','/market_state'])
def test_optional_exchange_only_operation_is_bound_to_its_exchange(tmp_path,path):
    # These Twelve Data catalog operations have optional exchange and no symbol.
    op=dict(operation(path),parameters=[dict(name='exchange',location='query',required=False,example=None)])
    exchange=dict(symbol='NASDAQ',identifier='NASDAQ',entity_kind='exchange')
    instrument=dict(symbol='AAPL',exchange='NASDAQ',entity_kind='instrument')
    assert p.compatible(op,exchange) is True and p.compatible(op,instrument) is False
    assert p.bind(op,exchange)==(path,dict(exchange='NASDAQ'),[])
    db=p.database(tmp_path)
    for index,asset in enumerate([exchange,instrument],1):
        db.execute('INSERT INTO assets(id,provider,identity,descriptor) VALUES(?,?,?,?)',
                   (index,'twelve',asset['symbol'],json.dumps(asset)))
    db.commit();db.close()
    seen=[]
    result=p.cycle(tmp_path,[op],{'TWELVE_DATA_API_KEY':'fixture'},run_id='optional-exchange',request_budget=2,
                   fetch=lambda provider,path,params,key:seen.append(params.copy()) or dict(data=[dict(exchange='NASDAQ')]))
    assert seen==[dict(exchange='NASDAQ')] and result['requests']==1


def test_twelve_optional_symbol_and_exchange_still_bind_the_instrument():
    # The actual time_series catalog marks symbol optional because other security
    # identifiers may be used; interval is the only required parameter here.
    op=dict(operation('/time_series'),parameters=[
        dict(name='interval',location='query',required=True,example=None),
        dict(name='symbol',location='query',required=False,example=None),
        dict(name='exchange',location='query',required=False,example=None)])
    asset=dict(symbol='AAPL',exchange='NASDAQ',entity_kind='instrument')
    assert p.compatible(op,asset) is True
    assert p.compatible(op,dict(symbol='NASDAQ',entity_kind='exchange')) is False
    assert p.bind(op,asset)==('/time_series',dict(interval='1day',symbol='AAPL',exchange='NASDAQ'),[])


def test_cached_optional_exchange_with_no_current_exchange_identity_is_blocked(tmp_path):
    op=dict(operation('/time_series'),parameters=[
        dict(name='symbol',location='query',required=False,example=None),
        dict(name='exchange',location='query',required=False,example=None)])
    db=p.database(tmp_path);p.seed(db,[op])
    asset=dict(symbol='AAPL',entity_kind='instrument')
    db.execute('INSERT INTO assets(id,provider,identity,descriptor) VALUES(?,?,?,?)',
               (1,'twelve','AAPL',json.dumps(asset)))
    db.execute('INSERT INTO jobs(operation,asset,path,params,status) VALUES(?,?,?,?,?)',
               (op['id'],1,op['path'],json.dumps(dict(symbol='AAPL',exchange='AAPL')),'PENDING'))
    db.commit();db.close()
    seen=[]
    result=p.cycle(tmp_path,[op],{'TWELVE_DATA_API_KEY':'fixture'},run_id='cached-unknown-exchange',
                   request_budget=1,fetch=lambda *args:seen.append(args) or [])
    assert seen==[] and result['requests']==0
    assert result['providers']['twelve']['blocked']==[
        dict(operation=op['id'],asset_specific=True,failure_code='CACHED_EXCHANGE_BINDING_BLOCKED')]


@pytest.mark.parametrize('exchange',[None,'','  '])
def test_twelve_symbol_shortcut_does_not_restore_an_empty_optional_exchange(exchange):
    op=dict(operation('/time_series'),parameters=[
        dict(name='symbol',location='query',required=False,example=None),
        dict(name='exchange',location='query',required=False,example=None)])
    assert p.bind(op,dict(symbol='AAPL',exchange=exchange,entity_kind='instrument'))==(
        '/time_series',dict(symbol='AAPL'),[])


def test_cycle_keeps_the_one_argument_rows_extension_contract(tmp_path,monkeypatch):
    original_rows=p.rows
    seen=[]
    def legacy_rows(data):
        seen.append(data)
        return original_rows(data)
    monkeypatch.setattr(p,'rows',legacy_rows)
    data={'values':[{'close':10.0},{'close':14.0}]}
    result=p.cycle(tmp_path,[operation('/quote')],{'TWELVE_DATA_API_KEY':'fixture'},
                   run_id='legacy-rows-hook',request_budget=1,fetch=lambda *args:data)
    entry=result['providers']['twelve']
    assert seen and all(page is data for page in seen)
    assert entry['status']=='COLLECTED_PARTIAL' and entry['collected_rows']==2
    assert entry['research_features'][0]['features']['close']['mean']==12


@pytest.mark.parametrize('path',[
    '/v5/market/kline','/v5/market/mark-price-kline',
    '/v5/market/index-price-kline','/v5/market/premium-index-price-kline',
])
def test_bybit_candles_remain_decodable_after_supplemental_extensions(tmp_path,monkeypatch,path):
    from tools import provider_supplemental_collection as supplemental
    # Install the real runtime bridge, then restore its global hooks so that
    # unrelated provider tests do not depend on test order.
    for name in ('rows','bind','seed','next_page','check_response'):
        monkeypatch.setattr(p,name,getattr(p,name))
    monkeypatch.setattr(p,'PROVIDERS',dict(p.PROVIDERS))
    monkeypatch.setattr(p,'CATALOG_PATHS',set(p.CATALOG_PATHS))
    supplemental.install_extensions()
    candles=[['1670608800000','90','120','80','100'],
             ['1670605200000','110','140','100','120']]
    if path=='/v5/market/kline':
        candles[0]+=['2','200'];candles[1]+=['4','480']
    result,opid=collect_bybit_candles(tmp_path,path,candles)
    entry=result['providers']['bybit']
    assert result['requests']==2 and entry['collected_rows']==3
    assert opid in entry['verified_operations']
    assert entry['research_features'][0]['features']['close']['mean']==110


def test_quiver_documented_bearer_authentication(monkeypatch):
    captured = {}
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, limit): return b'[]'
    class Opener:
        def open(self, request, timeout):
            captured['url'] = request.full_url
            captured['headers'] = {k.lower(): v for k, v in request.header_items()}
            return Response()
    monkeypatch.setattr(p.urllib.request, 'build_opener', lambda *args: Opener())
    assert p.request('quiver', '/beta/bulk/congress/politicians', {}, 'fixture-quiver') == []
    assert captured['headers']['authorization'] == 'Bearer fixture-quiver'
    assert captured['url'].startswith('https://api.quiverquant.com/beta/bulk/congress/politicians')
    assert 'fixture-quiver' not in captured['url']
