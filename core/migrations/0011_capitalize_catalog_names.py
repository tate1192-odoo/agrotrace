from django.db import migrations


ACRONYMS = frozenset({"DAP", "NPK", "MAP"})


def lower_tr(text):
    return "".join({"I": "ı", "İ": "i"}.get(ch, ch.lower()) for ch in (text or ""))


def upper_tr_first(text):
    if not text:
        return text
    first = {"i": "İ", "ı": "I"}.get(text[0], text[0].upper())
    return first + text[1:]


def normalize_name(value):
    words = " ".join((value or "").split()).split(" ")
    cleaned = []
    for word in words:
        if not word:
            continue
        if word.upper() in ACRONYMS:
            cleaned.append(word.upper())
        else:
            cleaned.append(upper_tr_first(lower_tr(word)))
    return " ".join(cleaned)


def forwards(apps, schema_editor):
    Crop = apps.get_model("core", "Crop")
    InputItem = apps.get_model("core", "InputItem")
    for crop in Crop.objects.all().iterator():
        target = normalize_name(crop.name)
        if target and target != crop.name:
            Crop.objects.filter(pk=crop.pk).update(name=target)
    for item in InputItem.objects.all().iterator():
        target = normalize_name(item.name)
        if target and target != item.name:
            InputItem.objects.filter(pk=item.pk).update(name=target)


class Migration(migrations.Migration):

    dependencies = [("core", "0010_stage1_labels_and_units")]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
