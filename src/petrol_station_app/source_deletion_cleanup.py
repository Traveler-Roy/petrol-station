"""Clear active inputs after the last source; keep revision and audit history.

The source-deletion caller owns permission checks and the entire transaction.
"""
from .revision_service import RevisionRepository
from .source_deletion_repository import SourceDeletionRepository


def clear_sourceless_days(connection, station, dates, revisions, reason):
    repository = SourceDeletionRepository(connection)
    cleared = []
    for day in sorted(set(dates)):
        day_id = repository.day_id(station, day)
        if day_id is None or repository.has_sources(day_id):
            continue
        # Retain monotonic revisions so old tabs cannot recreate deleted inputs.
        if 'object_revisions' in repository.tables:
            from .manual_supplement_service import SUPPLEMENT_CATEGORIES
            keys = repository.object_keys(station, day)
            keys |= {'shift', 'shift_report_confirmation', 'financial_facts'}
            keys |= {'supplement:' + category for category in SUPPLEMENT_CATEGORIES | {'daily_prices', 'daily_returns'}}
            keys |= repository.supplement_keys(day_id)
            financial_revision = repository.financial_revision(day_id)
            if financial_revision is not None:
                revision_repository = RevisionRepository(connection)
                previous = revision_repository.object_revision(station, day, 'financial_facts')
                revision_repository.save_object_revision(station, day, 'financial_facts',
                                                        max(previous, financial_revision), revisions.now())
            for key in sorted(keys):
                revisions.bump_in_connection(connection, station, day, key)
        counts = repository.clear_active_inputs(day_id)
        repository.reopen_day(day_id, revisions.now())
        revisions.append_fact_in_connection(connection, station, day, 'business_day_reset', 'daily',
            'cleared', {'removed_records': counts, 'after': None}, reason=reason)
        cleared.append(day)
    return cleared
