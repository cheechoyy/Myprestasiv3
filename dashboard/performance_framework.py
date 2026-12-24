"""Staff presentation order for the product framework shown on the landing page.

The keys match get_module_scores()['by_key']. Scoring and its order are independent.
"""

PERFORMANCE_FRAMEWORK = (
    ('Clinical Excellence', (
        ('clinical_delivery', 'Clinical Service Delivery', 'Procedure Log'),
        ('cpd', 'Knowledge & Competency', 'CPD Claim'),
        ('policies', 'Adherence to Policies & Protocols', 'SOP declarations'),
        ('documentation', 'Documentation', 'Documentation Audit'),
    )),
    ('Interpersonal Excellence', (
        ('mypsq', 'Patient Satisfaction', 'MyPSQ'),
        ('emotional_intelligence', 'Psychometric', 'Emotional intelligence reflections (EI)'),
        ('teamwork', 'Teamwork & Collaboration', 'Peer Kudos'),
        ('mentorship', 'Training & Mentorship', 'Mentoring hours'),
    )),
    ('Operational', (
        ('productivity', 'Productivity', ''),
        ('innovation', 'Innovation', ''),
    )),
)
