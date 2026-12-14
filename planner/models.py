from django.db import models


class FuelStation(models.Model):
    """One truck stop from the OPIS price file, with coordinates resolved offline."""

    opis_id = models.PositiveIntegerField(primary_key=True)
    name = models.CharField(max_length=120)
    address = models.CharField(max_length=200)
    city = models.CharField(max_length=80)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField()
    # The source file lists several prices for some stops; we keep the lowest.
    price = models.DecimalField(max_digits=10, decimal_places=8)
    lat = models.FloatField()
    lon = models.FloatField()

    class Meta:
        ordering = ["opis_id"]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state}) ${self.price}"
