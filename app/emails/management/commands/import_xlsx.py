from django.core.management.base import BaseCommand, CommandError

from emails.services import import_from_file 


class Command(BaseCommand):
    help = "Импорт рассылок из файла XLSX"

    def add_arguments(self, parser) -> None:
        parser.add_argument("file_path", type=str, help="Путь к файлу")

    def handle(self, *args, **options) -> None:
        try:
            result = import_from_file(options["file_path"])
        except FileNotFoundError as e:
            raise CommandError(str(e))
        except ValueError as e:
            raise CommandError(str(e))

        self.stdout.write(self.style.SUCCESS("Импорт завершён:"))
        self.stdout.write(f"  Обработано строк: {result.processed}")
        self.stdout.write(f"  Создано записей:  {result.created}")
        self.stdout.write(f"  Пропущено:        {result.skipped}")
        self.stdout.write(f"  Ошибок:           {result.errors}")
