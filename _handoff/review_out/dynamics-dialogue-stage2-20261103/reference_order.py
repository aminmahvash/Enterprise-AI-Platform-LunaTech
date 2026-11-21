"""Verify existing tool defaults; never reuse product SQL as the reference.

Sales catalog default_sort is empty. Existing paths deterministically use
ID DESC or CreatedOn DESC + ID DESC. Explicit latest must use the latter.
The returned SQL fragment is a closed constant, not text from the product.
"""
import re
import sqlglot
def opportunity_order(sql_shape,question):
 tree=sqlglot.parse_one(sql_shape,read='tsql');order=tree.args.get('order')
 actual=tuple((x.this.name.lower(),x.args.get('desc') is True) for x in order.expressions) if order else ()
 permitted={(('opportunityid',True),):'OpportunityId DESC',(('createdon',True),('opportunityid',True)):'CreatedOn DESC,OpportunityId DESC'}
 if actual not in permitted:raise ValueError('UNAPPROVED_REFERENCE_ORDER')
 latest=bool(re.search(r'آخرین|اخرین|جدیدترین',question))
 if latest and len(actual)!=2:raise ValueError('LATEST_CREATION_ORDER_REQUIRED')
 if not latest and re.search(r'مرتب|بر اساس|براساس',question):raise ValueError('EXPLICIT_SORT_REQUIRES_OWN_REFERENCE')
 return permitted[actual]
