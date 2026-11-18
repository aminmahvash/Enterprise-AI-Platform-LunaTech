from unittest import TestCase

from app.text2sql.entity_display import presentation
from app.text2sql.schema_manager import validate_proposal


class ActivityDisplayTest(TestCase):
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
