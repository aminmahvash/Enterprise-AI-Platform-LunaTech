"""Official metadata discovery with synthetic HTTP only; no source rows."""
import test_owner_general_chat as fixture  # reviewed isolated dependency bootstrap
import copy
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import Mock
from app.sql_agent.dynamics_metadata import DynamicsMetadataReader,MetadataScope,MetadataHttpTransport,refresh_document
from app.sql_agent.semantic_catalog import SemanticCatalogStore,MetadataReadBlocked
from app.sql_agent.catalog import CatalogConfigError

BASE='https://metadata.example.invalid/org/api/data/v9.1/'


class DynamicsMetadataTests(unittest.TestCase):
    def setUp(self):
        self.scope=MetadataScope('synthetic-tenant','synthetic-user',datetime.now(timezone.utc)+timedelta(minutes=5),('quote','invoice'),True)
        self.calls=[]
        self.http=Mock(side_effect=self.respond)
        self.reader=DynamicsMetadataReader(BASE,self.scope,self.http)

    def respond(self,url,**kwargs):
        self.calls.append(url)
        if 'RetrieveVersion()' in url:return {'Version':'9.1.synthetic'}
        if '/ManyToOneRelationships' in url:return {'value':[dict(MetadataId='relationship-proof',SchemaName='quote_customer_account',
            ReferencingEntity='quote',ReferencedEntity='account',ReferencingAttribute='customerid',ReferencedAttribute='accountid')]}
        if '/OneToManyRelationships' in url or '/ManyToManyRelationships' in url:return {'value':[]}
        if '/Microsoft.Dynamics.CRM.LookupAttributeMetadata' in url:return {'value':[dict(LogicalName='customerid',Targets=['account','contact'])]}
        if '/Microsoft.Dynamics.CRM.StatusAttributeMetadata' in url:return {'value':[dict(LogicalName='statuscode',OptionSet={'Options':[{'Value':7,'Label':{'LocalizedLabels':[{'LanguageCode':1065,'Label':'ساختگی'}]}}]})]}
        if '/Microsoft.Dynamics.CRM.DateTimeAttributeMetadata' in url:return {'value':[dict(LogicalName='createdon',DateTimeBehavior={'Value':'UserLocal'},Format='DateAndTime')]}
        if '/Microsoft.Dynamics.CRM.MoneyAttributeMetadata' in url:return {'value':[dict(LogicalName='totalamount',Precision=2,PrecisionSource=2)]}
        if '/Attributes?' in url:return {'value':[dict(LogicalName=n,SchemaName=n,AttributeType=t,MetadataId='attr-'+n,IsValidForRead=True,IsSecured=False,SourceType=s)
            for n,t,s in [('quoteid','Uniqueidentifier',0),('customerid','Customer',0),('statuscode','Status',0),('createdon','DateTime',0),('totalamount','Money',2)]]}
        if "EntityDefinitions(LogicalName='quote')" in url:return dict(MetadataId='quote-proof',LogicalName='quote',SchemaName='Quote',EntitySetName='quotes',PrimaryIdAttribute='quoteid',PrimaryNameAttribute='name')
        return {'value':[dict(MetadataId='quote-proof',LogicalName='quote',EntitySetName='quotes',IsCustomEntity=False)]}

    def test_discovery_does_not_read_records_or_authorize_data(self):
        items=self.reader.discover()
        self.assertEqual(items[0]['logical_name'],'quote');self.assertFalse(items[0]['data_authorized'])
        self.assertTrue(all('EntityDefinitions' in u for u in self.calls))

    def test_extract_keeps_physical_mapping_relationship_and_business_unknown(self):
        doc=self.reader.extract('quote')
        self.assertFalse(doc['enabled']);self.assertFalse(doc['data_authorized'])
        self.assertEqual(doc['connector'],{'status':'unconfirmed'})
        self.assertEqual(doc['columns']['customerid']['targets'],['account','contact'])
        self.assertEqual(doc['relationships'][0]['application_status'],'confirmed')
        self.assertEqual(doc['relationships'][0]['sql_join_status'],'unconfirmed')
        self.assertEqual(doc['columns']['createdon']['date_behavior'],{'Value':'UserLocal'})
        self.assertEqual(doc['columns']['totalamount']['currency_relationship'],'unconfirmed')
        self.assertEqual(doc['columns']['totalamount']['freshness'],'recheck_at_execution')
        self.assertEqual(doc['columns']['statuscode']['options'][0]['Value'],7)

    def test_expired_or_unapproved_metadata_never_calls_transport(self):
        for scope,entity in [(replace(self.scope,expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)),'quote'),(self.scope,'salesorder')]:
            self.reader.scope=scope;self.http.reset_mock()
            with self.assertRaises(MetadataReadBlocked):self.reader.extract(entity)
            self.http.assert_not_called()

    def test_scope_rechecked_after_http(self):
        def expired(*a,**k):
            self.reader.scope=replace(self.scope,expires_at=datetime.now(timezone.utc)-timedelta(seconds=1))
            return {'value':[]}
        self.http.side_effect=expired
        with self.assertRaises(MetadataReadBlocked):self.reader.discover()
        self.http.assert_called_once()

    def test_pagination_cannot_escape_or_change_entity_or_read_records(self):
        for link in ('https://evil.invalid/EntityDefinitions','../../accounts',BASE+'quotes',
                BASE+"EntityDefinitions(LogicalName='invoice')/Attributes",BASE+'EntityDefinitions?$skiptoken=same'):
            self.http.reset_mock();self.http.side_effect=None
            self.http.return_value={'value':[],'@odata.nextLink':link}
            with self.assertRaises((MetadataReadBlocked,CatalogConfigError)):self.reader.discover()
            self.assertLessEqual(self.http.call_count,2)

    def test_complete_pagination_and_limits(self):
        self.http.side_effect=[{'value':[dict(LogicalName='quote')],'@odata.nextLink':BASE+'EntityDefinitions?$skiptoken=two'},
            {'value':[dict(LogicalName='invoice')]}]
        self.assertEqual([x['logical_name'] for x in self.reader.discover()],['quote','invoice'])
        self.http.side_effect=None;self.http.return_value={'value':[{},{}]};self.reader.max_items=1
        with self.assertRaises(CatalogConfigError):self.reader.discover()

    def test_connector_column_mapping_requires_independent_evidence(self):
        self.reader.bindings={'quote':dict(status='verified_connector_metadata',evidence='synthetic SQL projection',
            schema='dbo',physical_name='FilteredSyntheticQuote',columns={'quoteid':dict(name='QuoteId',type='uniqueidentifier',nullable=False,capabilities=['display'])})}
        doc=self.reader.extract('quote')
        self.assertEqual(doc['connector']['physical_name'],'FilteredSyntheticQuote')
        self.assertEqual(doc['columns']['quoteid']['connector_column'],'QuoteId')
        self.assertEqual(doc['columns']['quoteid']['nullable'],False)
        self.assertEqual(doc['relationships'][0]['sql_join_status'],'unconfirmed')

    def test_refresh_preserves_semantics_and_detects_removed_fields(self):
        previous=self.reader.extract('quote');previous['organizational_semantics']={'sale':{'definition':'synthetic owner choice','source':'owner-decision'}}
        current=copy.deepcopy(previous);current['columns'].pop('totalamount');current['organizational_semantics']={}
        result=refresh_document(previous,current)
        self.assertEqual(result['organizational_semantics'],previous['organizational_semantics'])
        self.assertEqual(result['changes']['removed'],['totalamount']);self.assertFalse(result['enabled'])

    def test_existing_store_keeps_metadata_drafts_nonpublishable_and_continues_blocked_item(self):
        snapshot=fixture.fixture.catalog.get_active_sources()
        with tempfile.TemporaryDirectory() as folder:
            store=SemanticCatalogStore(Path(folder),snapshot)
            generation=store.current()['generation'];active=store.current()['active']
            r=store.extract_application_metadata(['salesorder','quote'],self.reader,'synthetic-owner',generation)
            self.assertEqual([i['status'] for i in r['results']],['blocked','metadata_only'])
            self.assertEqual(store.current()['active'],active)
            ident=r['results'][1]['draft_id']
            with self.assertRaises(CatalogConfigError):store.publish('synthetic-owner',r['generation'],draft_id=ident)
            self.assertEqual(store.current()['active'],active)

    def test_actual_store_refresh_retains_separate_sourced_semantics(self):
        snapshot=fixture.fixture.catalog.get_active_sources()
        with tempfile.TemporaryDirectory() as folder:
            store=SemanticCatalogStore(Path(folder),snapshot)
            first=store.extract_application_metadata(['quote'],self.reader,'synthetic-owner',0)
            ident=first['results'][0]['draft_id']
            definitions={'sale_basis':{'definition':'invoice after owner review','source':'synthetic owner decision'}}
            store.review_application_semantics(ident,definitions,'synthetic-owner',0)
            with self.assertRaises(CatalogConfigError):store.review_application_semantics(ident,definitions,'synthetic-owner',0)
            second=store.extract_application_metadata(['quote'],self.reader,'synthetic-owner',store.current()['generation'])
            new=store.current()['drafts'][second['results'][0]['draft_id']]['document']
            self.assertEqual(new['organizational_semantics'],definitions)
            self.assertFalse(new['enabled'])
            with self.assertRaises(CatalogConfigError):store.review_application_semantics(ident,{'sale_basis':{'definition':'missing source'}},'synthetic-owner',1)

    def test_http_transport_get_only_no_redirect_and_bounded_body(self):
        response=Mock(status_code=200);response.iter_bytes.return_value=[b'{"value":[]}']
        client=Mock();client.stream.return_value.__enter__=Mock(return_value=response)
        client.stream.return_value.__exit__=Mock(return_value=False)
        transport=MetadataHttpTransport(client)
        self.assertEqual(transport(BASE+'EntityDefinitions',timeout=2,max_bytes=100),{'value':[]})
        self.assertEqual(client.stream.call_args.args[0],'GET')
        self.assertIs(client.stream.call_args.kwargs['follow_redirects'],False)
        response.status_code=302
        with self.assertRaises(MetadataReadBlocked):transport(BASE,timeout=2,max_bytes=100)
        response.status_code=200;response.iter_bytes.return_value=[b'x'*101]
        with self.assertRaises(MetadataReadBlocked):transport(BASE,timeout=2,max_bytes=100)


if __name__=='__main__':unittest.main()
