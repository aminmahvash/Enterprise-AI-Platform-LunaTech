
def regression_cases(client,profile,reader):
    historic=json.loads((QBANK/'FOLLOWUP-OVERVIEW-R-FINAL.json').read_text(encoding='utf-8'))
    questions={r['label']:r['question'] for r in historic if r.get('label','').startswith('R')}
    questions.update(A1='امروز چه فعالیت‌هایی ثبت شده؟',A2='این ماه چه کسی بیشترین فعالیت را داشته؟',
                     A4='این ماه چه کسی بیشترین تیکت را جواب داده؟')
    def rows(result):
        return (result.get('table') or {}).get('rows',[])
    def numbers(table):
        return [x for row in table for x in row.values() if type(x)==int]
    def includes(row,value):
        return value is not None and any(str(item).strip().casefold()==str(value).strip().casefold() for item in row.values())
    def fetch(stmt,args=(),limit=50):
        return ref(reader,stmt,args,limit)[0]
    def scalar(stmt,args=()):
        return first_value(fetch(stmt,args,1))
    def contents(table,reference,field):
        return len(table)==len(reference) and all(
            any(includes(row,expected[field]) for row in table) for expected in reference)
    open_sql='SELECT TicketNumber FROM dbo.Incident WHERE StateCode=0 ORDER BY CreatedOn DESC, IncidentId DESC'
    top_rank='SELECT TOP (5) COUNT_BIG(IncidentId) AS n FROM dbo.Incident WHERE CustomerId IS NOT NULL AND CustomerIdType IN (1,2) GROUP BY CustomerId,CustomerIdType ORDER BY n DESC'
    email_sql=('SELECT TOP (1) WITH TIES u.InternalEMailAddress AS email, COUNT_BIG(i.IncidentId) AS n '
               'FROM dbo.Incident i JOIN dbo.SystemUser u ON i.OwnerId=u.SystemUserId WHERE i.StateCode=0 '
               'GROUP BY u.SystemUserId,u.InternalEMailAddress ORDER BY COUNT_BIG(i.IncidentId) DESC')
    op_filter=' FROM dbo.OpportunityBase WHERE StatusCode IN (1,2)'
    cases=[f'R{i:02}' for i in range(1,16)]+['A1','A2','A4','R04-2','R04-3','R09-2','R09-3']
    if MODE.startswith('regression-extra-'):
        cases=[MODE.rsplit('-',1)[-1]]
    sessions={}
    traces={}
    for case in cases:
        label=case.split('-')[0]
        previous={'R02':'R01','R03':'R02','R13':'R12'}.get(label)
        setup=[traces[previous]] if previous in traces else []
        session=sessions.get(previous)
        if previous and not session:
            save({'label':case,'question':questions[label],'reason':'missing_test_context',
                  'setup':setup,'matched':False})
            continue
        result,log=ask(client,profile,questions[label],session)
        traces[label]=log['trace']
        if log['reason']=='done':
            sessions[label]=result.get('session_id')
        table=rows(result); displayed=numbers(table)
        answer=None;expected=None
        if label=='R01':
            expected=scalar('SELECT COUNT_BIG(IncidentId) AS n FROM dbo.Incident WHERE StateCode=0')
            answer=first_value(table)
            matched=answer==expected
        elif label in ('R02','R12'):
            expected_rows=fetch(open_sql)
            expected=len(expected_rows); answer=len(table)
            matched=contents(table,expected_rows,'TicketNumber')
        elif label in ('R03','R13'):
            expected_rows=fetch(open_sql)
            idx=2 if label=='R03' else 3
            expected='تطبیق شمارهٔ ردیف انتخابی'
            answer=len(table)
            ticket=expected_rows[idx]['TicketNumber']
            matched=bool(table) and (includes(table[0],ticket) or ticket in result.get('answer',''))
        elif label=='R04':
            expected=[r['n'] for r in fetch(top_rank,limit=5)]
            answer=displayed
            matched=answer==expected
        elif label=='R05':
            expected=scalar('SELECT COUNT_BIG(OpportunityId) AS n'+op_filter)
            answer=first_value(table)
            matched=answer==expected
        elif label=='R06':
            candidates=fetch('SELECT Telephone1 FROM dbo.Account WHERE Name=?',('نیرو فراب پاسارگاد',),2)
            expected='تلفن ثبت‌شده'
            answer=len(table)
            matched=len(table)==1 and len(candidates)==1 and includes(table[0],candidates[0]['Telephone1'])
        elif label=='R07':
            expected=scalar('SELECT COUNT_BIG(SystemUserId) AS n FROM dbo.SystemUser WHERE IsDisabled=0')
            answer=first_value(table)
            matched=answer==expected
        elif label=='R08':
            reference=fetch('SELECT FullName,Title FROM dbo.SystemUser WHERE IsDisabled=0')
            expected=len(reference);answer=len(table)
            matched=len(table)==expected and all(any(includes(row,person['FullName']) and
                (not person['Title'] or includes(row,person['Title'])) for row in table) for person in reference)
        elif label=='R09':
            reference=fetch(email_sql)
            expected={'top_count':reference[0]['n'] if reference else None,'single_email':True}
            answer={'rows':len(table),'first_count':next((v for v in table[0].values() if type(v) is int),None) if table else None}
            matched=bool(table) and any(includes(table[0],item['email']) for item in reference)
            matched=matched and (answer['first_count'] in (None,expected['top_count']))
            log['first_row_correct']=matched
            log['single_row_correct']=matched and len(table)==1
        elif label=='R10':
            reference=fetch('SELECT c.FullName FROM dbo.Contact c JOIN dbo.Account a ON c.ParentCustomerId=a.AccountId WHERE a.Name=?',('ملک مقوا',))
            expected=len(reference);answer=len(table)
            matched=contents(table,reference,'FullName')
        elif label=='R11':
            expected=scalar('SELECT COUNT_BIG(ContactId) AS n FROM dbo.Contact WHERE CreatedOn >= ? AND CreatedOn < ?',period('month'))
            answer=first_value(table)
            matched=answer==expected
        elif label=='R14':
            reference=fetch('SELECT Name'+op_filter)
            expected=len(reference);answer=len(table)
            matched=contents(table,reference,'Name')
        elif label=='R15':
            reference=fetch('SELECT TOP (50) Name FROM dbo.Account ORDER BY CreatedOn DESC, AccountId DESC')
            expected=len(reference);answer=len(table)
            matched=contents(table,reference,'Name')
        elif label=='A1':
            expected=scalar('SELECT COUNT_BIG(ActivityId) AS n FROM dbo.ActivityPointer WHERE CreatedOn >= ? AND CreatedOn < ? AND ActivityTypeCode NOT IN (?,?)',period('day')+(10119,10121))
            answer=len(table)
            matched=answer==expected
        elif label=='A2':
            reference=fetch('SELECT TOP(5) CreatedByName,COUNT_BIG(ActivityId) n FROM dbo.ActivityPointer WHERE CreatedOn >= ? AND CreatedOn < ? AND ActivityTypeCode NOT IN (?,?) GROUP BY CreatedByName ORDER BY n DESC,CreatedByName',period('month')+(10119,10121),5)
            expected=[item['n'] for item in reference];answer=displayed
            log['system_labels']=sum('کاربر سیستمی' in str(value) for row in table for value in row.values())
            matched=answer==expected and log['system_labels']>0
        else:
            expected='unsupported_concept، بدون SQL و عدد'
            answer=log['reason']
            matched=(answer=='unsupported_concept' and not result.get('meta',{}).get('executed_sql')
                     and not table and not any(char.isdigit() for char in result.get('answer','')))
        expected_path=log['path']!='overview'
        save({**log,'label':case,'number':answer,'reader':expected,'setup':setup,
              'matched':bool(matched and expected_path),'unexpected_overview':not expected_path})
