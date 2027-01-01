# Development Notes

## Quick Commands

Everything runs in Docker; see `make help`.

```bash
# Start development
make server

# Run tests
make test

# Format code / check formatting, lint and types
make format
make lint

# Database reset
make destroy
make migrate
make seed

# Create and apply migrations
make makemigrations
make migrate

# Shell in the app container
make bash
```

## Next Steps

Open work is tracked in [GitHub issues](https://github.com/mannmartin/plutos/issues); product decisions are in [DECISIONS.md](DECISIONS.md).

## Notes

- Remember to run migrations after model changes
- Always write tests first (TDD)
- Use factories for test data
- Seed database for development with `python manage.py seed_db`
