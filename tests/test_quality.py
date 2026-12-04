import unittest
from unittest.mock import patch

from src import config
from src.quality import validate_duration, validate_script, validate_visuals
from src.pipeline import produce_one


class QualityTests(unittest.TestCase):
    def script(self):
        return {'title': 'Why octopuses have three hearts', 'hook': 'Octopuses have three hearts.',
                'narration': 'Octopuses have three hearts. ' + 'word ' * 76,
                'sources': ['https://example.org/source']}

    def test_script_and_hook(self):
        script = self.script()
        validate_script(script)
        script['hook'] = 'A different opening'
        with self.assertRaises(ValueError):
            validate_script(script)

    def test_sources_and_length(self):
        for change in ({'sources': []}, {'narration': 'Too short'}):
            script = {**self.script(), **change}
            with self.assertRaises(ValueError):
                validate_script(script)

    def test_duration_limits(self):
        validate_duration(30)
        for value in (0, 17, 46, float('nan')):
            with self.assertRaises(ValueError):
                validate_duration(value)

    def test_no_placeholder_publication(self):
        validate_visuals([{'type': 'video'}])
        for clips in ([], [{'type': 'image', 'placeholder': True}]):
            with self.assertRaises(ValueError):
                validate_visuals(clips)

    def test_local_batch_never_drains_upload_backlog(self):
        import daily
        with patch('sys.argv', ['daily.py', '--no-upload', '--count', '1']), \
             patch.object(daily.pipeline, 'produce_one', return_value={'ok': True, 'title': 'test'}), \
             patch.object(daily, '_campaign_niches', return_value=[]), \
             patch('upload_backlog.main_auto') as upload:
            daily.main()
            upload.assert_not_called()


if __name__ == '__main__':
    unittest.main()
