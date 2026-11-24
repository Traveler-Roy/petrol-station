"""Resolve formal volume acknowledgements against the facts used for analysis."""
import json

from . import paths
from .file_utils import contained_path
from .revision_service import RevisionRepository
from .financial_rules import GENERATED_FINANCIAL_RULE_VERSION


def analysis_view(service, repository, station, day):
    view = service.view(station, day, include_report_tokens=False)
    if view['settlement']['can_generate']:
        return view
    differences = service.readiness_from_view(station, view)['confirmable_volume_differences']
    if not differences:
        return view
    batch = repository.current_formal_batch(station, day)
    if batch is None:
        return view
    record = RevisionRepository(repository.connection).latest_fact(
        station, day, 'report_volume_confirmation', str(batch['id']))
    if record is None:
        record = archived_confirmation(station, day, batch)
    if (isinstance(record, dict) and record.get('financial_revision') == view['revision']
            and record.get('source_revision') == batch['source_revision'] and record.get('differences') == differences):
        view['volume_difference_batch_id'] = batch['id']
    return view


def archived_confirmation(station, day, batch):
    """Earlier formal batches recorded explicit acceptance only in their manifest."""
    try:
        path = contained_path(paths.reports_dir(), paths.application_root() / batch['output_dir'], 'manifest.json')
        manifest = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError, RuntimeError):
        return None
    if not isinstance(manifest, dict):
        return None
    readiness = manifest.get('report_readiness')
    confirmation = manifest.get('volume_difference_confirmation')
    if (manifest.get('station_name') == station and manifest.get('business_date') == day
            and manifest.get('mode') == 'formal' and manifest.get('financial_rule_version') == GENERATED_FINANCIAL_RULE_VERSION
            and manifest.get('source_revision') == batch['source_revision']
            and isinstance(readiness, dict) and isinstance(confirmation, dict)):
        return {**confirmation, 'financial_revision': readiness.get('financial_revision')}
    return None


def period_completeness(days, selected, missing):
    accepted = [v['business_date'] for v in selected if v.get('volume_difference_batch_id')]
    pending = [v['business_date'] for v in selected if not v['settlement']['can_generate']
               and not v.get('volume_difference_batch_id')]
    return {'complete': bool(days) and not (missing or pending or accepted), 'missing_days': missing,
            'unconfirmed_days': pending, 'accepted_volume_difference_days': accepted}
