import unittest
from reference_order import opportunity_order
BASE='SELECT TOP 0 OpportunityId FROM dbo.OpportunityBase WHERE StatusCode IN (?,?,?) ORDER BY '
class Reference(unittest.TestCase):
 def test_documented_default_id(self):self.assertEqual(opportunity_order(BASE+'OpportunityId DESC','فهرست فرصت‌های برنده یا باز را نشان بده'),'OpportunityId DESC')
 def test_documented_default_created(self):self.assertEqual(opportunity_order(BASE+'CreatedOn DESC,OpportunityId DESC','فرصت های باز و برنده را لیست کن'),'CreatedOn DESC,OpportunityId DESC')
 def test_latest_cannot_weaken_to_id(self):
  with self.assertRaises(ValueError):opportunity_order(BASE+'OpportunityId DESC','آخرین 10 فرصت فروش')
  self.assertEqual(opportunity_order(BASE+'CreatedOn DESC,OpportunityId DESC','آخرین 10 فرصت فروش'),'CreatedOn DESC,OpportunityId DESC')
 def test_unapproved_or_explicit_other_order_rejected(self):
  for sql,q in ((BASE+'OpportunityId ASC','فهرست فرصت'),(BASE+'Name DESC','فهرست فرصت'),(BASE+'OpportunityId DESC','بر اساس نام مرتب کن')):
   with self.subTest(q=q),self.assertRaises(ValueError):opportunity_order(sql,q)
if __name__=='__main__':unittest.main()
