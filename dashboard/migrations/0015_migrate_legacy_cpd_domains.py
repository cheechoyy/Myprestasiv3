from django.db import migrations


LEGACY_CPD_DOMAIN_MAP = {
    'PAEDIATRICS': 'CHILD_ADOLESCENT',
    'GERIATRIC': 'GERIATRIC_PALLIATIVE',
    'MATERNAL_CHILD_HEALTH': 'WOMENS_HEALTH',
    'INTERNAL_MEDICINE': 'NCD',
    'SURGERY': 'NCD',
}


def migrate_legacy_cpd_domains(apps, schema_editor):
    """
    Peta kod domain CPD lama kepada taksonomi KKM semasa.

    Rekod dengan kkm_domain NULL/kosong sengaja tidak disentuh supaya status
    legacy asal dikekalkan. Tiada rekod dicipta atau dipadam.
    """
    CPDClaim = apps.get_model('dashboard', 'CPDClaim')
    for old_domain, new_domain in LEGACY_CPD_DOMAIN_MAP.items():
        CPDClaim.objects.filter(kkm_domain=old_domain).update(
            kkm_domain=new_domain
        )


class Migration(migrations.Migration):

    dependencies = [
        ('dashboard', '0014_alter_cpdclaim_kkm_domain'),
    ]

    operations = [
        migrations.RunPython(
            migrate_legacy_cpd_domains,
            migrations.RunPython.noop,
        ),
    ]
