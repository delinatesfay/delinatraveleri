from django import forms
from django.forms import TextInput, CharField, inlineformset_factory, BaseInlineFormSet

from .models import CashJournalModel

# Note: All forms are currently commented out as they were for models that don't exist
# Forms will be added when proper Django models are created for reporting functionality