"""Prepared output must use proven projection labels; raw values stay intact."""
import unittest
import test_sql_agent_owner_open as old


class PreparedDisplay(unittest.TestCase):
    setUp=old.OwnerOpen.setUp
    ask=old.OwnerOpen.ask
    execute=old.OwnerOpen.execute

    def test_open_lists_have_persian_headings_and_known_state_labels(self):
        for stream in (False,True):
            self.calls.clear()
            result,answer,terminal=self.ask(stream,'تیکتهای باز')
            self.assertEqual(result['meta']['status'],'done',result)
            self.assertEqual(len(self.calls),1)
            table=result['table']
            self.assertEqual(table.get('column_labels',{}).get('ticket'),'شماره تیکت')
            self.assertEqual(table.get('column_labels',{}).get('title'),'عنوان')
            self.assertEqual(table.get('column_labels',{}).get('description'),'شرح')
            self.assertEqual(table.get('column_labels',{}).get('state'),'وضعیت کلی')
            self.assertIn('فعال',table.get('value_labels',{}).get('state',{}).get('0',''))
            self.assertTrue(all(type(row['state']) is int for row in table['rows']))
            self.provider.assert_not_called();self.agent.answer.assert_not_called()
            history=self.service._sessions.get(result['session_id'])
            self.assertEqual([m['role'] for m in history],['user','assistant'])
            self.assertEqual(history[-1]['content'],answer)
            if terminal:self.assertEqual(terminal['status'],'done')

    def test_unmapped_status_is_transparent_not_guessed_or_translated(self):
        result,answer,_=self.ask(False,'تیکتهای باز')
        table=result['table']
        self.assertTrue(table.get('display_notes'))
        self.assertNotIn('1',table.get('value_labels',{}).get('status',{}))
        # Fixture IDs are sorted descending by the prepared latest builder;
        # the highest of the three active fixture records has StatusCode=3.
        self.assertEqual(table['rows'][0]['status'],3)


if __name__=='__main__':unittest.main()
