from unittest import TestCase

from app.text2sql.entity_display import presentation
from app.text2sql.schema_manager import validate_proposal


class ActivityDisplayTest(TestCase):
    def test_system_user_marking_comes_only_from_metadata(self):
        spec = dict(panel_columns=['Creator'], columns={'Creator': {'type': 'nvarchar'}},
                    system_users=['Synthetic Automation'], person_columns=['Creator'])
        table = {'columns': ['Creator'], 'rows': [['Synthetic Automation'], ['Synthetic Human']]}
        value = presentation(table, spec=spec)
        self.assertEqual(value['rows'][0][0], 'Synthetic Automation (کاربر سیستمی)')
        self.assertEqual(value['rows'][1][0], 'Synthetic Human')

    def test_actual_end_uses_tehran_and_jalali_instead_of_iso_utc(self):
        spec = dict(panel_columns=['ActualEnd'], columns={'ActualEnd': {'type': 'datetime', 'timezone': 'UTC'}})
        value = presentation({'columns': ['ActualEnd'], 'rows': [['2026-11-18T12:00:00']]}, spec=spec)
        text = str(value['rows'][0][0])
        self.assertNotIn('2026-', text)
        self.assertNotIn('T12:', text)
        self.assertIn('15:30', text)

    def test_unknown_option_and_entity_codes_are_never_displayed_as_numbers(self):
        names = ['StatusCode', 'RegardingObjectTypeCode', 'ActivityTypeCode', 'new_Choice']
        spec = dict(panel_columns=names, columns={name: {'type': 'int'} for name in names},
                    codes={'StatusCode': {'1': 'باز'}, 'RegardingObjectTypeCode': {},
                           'ActivityTypeCode': {'10011': 'پیامک'}, 'new_Choice': {'1': 'اول'}})
        value = presentation({'columns': names, 'rows': [[5, 10012, 10011, 9]]}, spec=spec)
        cells = value['rows'][0]
        self.assertEqual(cells, ['نامشخص', 'سایر', 'پیامک', 'نامشخص'])

    def test_owner_display_labels_cannot_invent_a_code(self):
        structure = dict(columns={'Choice': {}}, option_labels={'Choice': [{'code': 1, 'label': 'اول'}]})
        proposal, rejected = validate_proposal({'value_labels': {'Choice': {'999': 'ساختگی'}}}, structure)
        self.assertEqual(proposal['value_labels'], {})
        self.assertEqual(rejected[0]['field'], 'value_labels')
