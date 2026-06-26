import pytest
import pandas as pd
import time
from unittest.mock import patch
from faker import Faker

from emails.models import EmailMessage, ImportTask
from emails.services import import_from_file


@pytest.fixture
def import_task():
    return ImportTask.objects.create(file_name="initial.xlsx")


@pytest.fixture
def valid_xlsx_file(tmp_path):
    file_path = tmp_path / "valid.xlsx"
    df = pd.DataFrame({
        "external_id": ["ext1", "ext2", "ext3"],
        "user_id": ["1", "2", "3"],
        "email": ["a@test.com", "b@test.com", "c@test.com"],
        "subject": ["Sub1", "Sub2", "Sub3"],
        "message": ["Msg1", "Msg2", "Msg3"]
    })
    df.to_excel(file_path, index=False)
    return str(file_path)


@pytest.fixture
def missing_cols_xlsx_file(tmp_path):
    file_path = tmp_path / "missing.xlsx"
    df = pd.DataFrame({
        "external_id": ["ext1"],
        "user_id": ["1"],
    })
    df.to_excel(file_path, index=False)
    return str(file_path)


@pytest.fixture
def invalid_data_xlsx_file(tmp_path):
    file_path = tmp_path / "invalid.xlsx"
    df = pd.DataFrame({
        "external_id": ["ext1", "ext2"],
        "user_id": ["1", "2"],
        "email": ["valid@test.com", "not-an-email"], 
        "subject": ["Sub1", "Sub2"],
        "message": ["Msg1", "Msg2"]
    })
    df.to_excel(file_path, index=False)
    return str(file_path)


@pytest.fixture
def duplicate_chunk_xlsx_file(tmp_path):
    file_path = tmp_path / "dup_chunk.xlsx"
    df = pd.DataFrame({
        "external_id": ["ext1", "ext1", "ext2"],
        "user_id": ["1", "1", "2"],
        "email": ["a@test.com", "a@test.com", "b@test.com"],
        "subject": ["Sub1", "Sub1", "Sub2"],
        "message": ["Msg1", "Msg1", "Msg2"]
    })
    df.to_excel(file_path, index=False)
    return str(file_path)


@pytest.mark.django_db
class TestImportFromFile:
    
    @patch("emails.services.send_email_task.delay")
    def test_successful_import(self, mock_delay, valid_xlsx_file):
        result = import_from_file(valid_xlsx_file, chunk_size=2)

        assert result.processed == 3
        assert result.created == 3
        assert result.skipped == 0
        assert result.errors == 0

        assert EmailMessage.objects.count() == 3
        assert ImportTask.objects.count() == 1
        assert mock_delay.call_count == 3

    @patch("emails.services.send_email_task.delay")
    def test_missing_columns(self, mock_delay, missing_cols_xlsx_file):
        result = import_from_file(missing_cols_xlsx_file)

        assert result.processed == 1
        assert result.errors == 1
        assert result.created == 0
        assert mock_delay.call_count == 0

    @patch("emails.services.send_email_task.delay")
    def test_invalid_data(self, mock_delay, invalid_data_xlsx_file):
        result = import_from_file(invalid_data_xlsx_file)

        assert result.processed == 2
        assert result.errors == 1
        assert result.created == 1
        assert mock_delay.call_count == 1

    @patch("emails.services.send_email_task.delay")
    def test_deduplication_within_chunk(self, mock_delay, duplicate_chunk_xlsx_file):
        result = import_from_file(duplicate_chunk_xlsx_file)

        assert result.processed == 3
        assert result.skipped == 1
        assert result.created == 2
        assert mock_delay.call_count == 2

    @patch("emails.services.send_email_task.delay")
    def test_deduplication_with_db(self, mock_delay, valid_xlsx_file, import_task):
        EmailMessage.objects.create(
            import_task=import_task,
            external_id="ext1",
            user_id="1",
            email="a@test.com",
            subject="Sub1",
            message="Msg1"
        )

        result = import_from_file(valid_xlsx_file)

        assert result.processed == 3
        assert result.skipped == 1
        assert result.created == 2
        assert EmailMessage.objects.count() == 3
        assert mock_delay.call_count == 2

    def test_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            import_from_file("nonexistent_file.xlsx")

    @patch("emails.services.send_email_task.delay")
    def test_performance(self, mock_delay, tmp_path):
        fake = Faker()
        num_messages = 10000
        
        data = {
            "external_id": [f"ext_{i}" for i in range(num_messages)],
            "user_id": [str(i % 1000) for i in range(num_messages)],
            "email": [fake.email() for _ in range(num_messages)],
            "subject": [fake.sentence(nb_words=6) for _ in range(num_messages)],
            "message": [fake.text(max_nb_chars=200) for _ in range(num_messages)]
        }
        
        df = pd.DataFrame(data)
        file_path = tmp_path / "large_dataset.xlsx"
        
        df.to_excel(file_path, index=False)
        
        start_time = time.time()
        result = import_from_file(str(file_path), chunk_size=1000)
        end_time = time.time()
        
        elapsed_time = end_time - start_time
        
        assert result.processed == num_messages
        assert result.created == num_messages
        assert elapsed_time < 60, (
            f"Import took {elapsed_time:.2f} seconds, which exceeds the 60 seconds limit."
        )
