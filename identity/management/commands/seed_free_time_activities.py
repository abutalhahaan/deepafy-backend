from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from identity.models import FreeTimeActivity


ACTIVITY_GROUPS = """
Reading Books|Reading Newspapers|Reading Magazines|Reading Comics|Reading Novels|Reading Poetry|Reading Blogs|Reading Articles|Reading Religious Books|Reading Biographies

Watching Movies|Watching Television|Watching Documentaries|Watching Anime|Watching Drama Series|Watching YouTube|Watching Sports|Watching News|Listening to Music|Listening to Podcasts

Playing Football|Playing Cricket|Playing Badminton|Playing Basketball|Playing Volleyball|Playing Tennis|Playing Table Tennis|Playing Golf|Playing Chess|Playing Carrom

Walking|Jogging|Running|Cycling|Swimming|Hiking|Camping|Fishing|Boating|Horse Riding

Gardening|Planting Trees|Growing Flowers|Growing Vegetables|Indoor Gardening|Caring for Plants|Bird Watching|Nature Watching|Stargazing|Exploring Nature

Cooking|Baking|Making Desserts|Trying New Recipes|Making Tea|Making Coffee|Outdoor Cooking|Food Tasting|Food Photography|Learning Cooking Techniques

Drawing|Painting|Sketching|Digital Art|Calligraphy|Crafting|Sewing|Knitting|Origami|Woodworking

Photography|Videography|Video Editing|Photo Editing|Graphic Design|Music Production|Playing Guitar|Playing Piano|Singing|Dancing

Travelling|Road Trips|Visiting Historical Places|Visiting Museums|Visiting Parks|Exploring New Places|Visiting Restaurants|Exploring Local Markets|Sightseeing|Beach Walking

Spending Time with Family|Playing with Children|Visiting Relatives|Talking with Friends|Meeting Friends|Making New Friends|Family Gatherings|Family Picnics|Community Events|Socializing

Learning New Skills|Learning Languages|Online Courses|Practicing English|Learning Coding|Learning Technology|Learning Business Skills|Learning Financial Skills|Learning History|Learning Science

Computer Browsing|Internet Research|Exploring Technology|Building Websites|Developing Applications|Exploring Artificial Intelligence|Testing Software|Learning Electronics|Building Robots|Computer Programming

Playing Video Games|Playing Mobile Games|Playing Board Games|Solving Puzzles|Solving Sudoku|Solving Crosswords|Playing Word Games|Playing Card Games|Playing Dominoes|Playing Online Games

Meditation|Practicing Yoga|Relaxing|Taking Naps|Listening to Nature Sounds|Deep Breathing|Journaling|Writing a Diary|Planning Personal Goals|Self Reflection

Volunteering|Helping Neighbors|Helping Others|Community Service|Donating Items|Cleaning Public Areas|Supporting Local Events|Participating in Social Activities|Helping Students|Caring for Animals

Pet Care|Playing with Pets|Training Pets|Feeding Birds|Visiting Animal Shelters|Watching Animals|Learning about Wildlife|Collecting Stamps|Collecting Coins|Collecting Antiques

Shopping|Window Shopping|Organizing Personal Items|Cleaning the House|Decorating the Home|Home Improvement|Repairing Household Items|Washing Vehicles|Organizing Books|Rearranging Furniture

Writing Stories|Writing Poems|Creative Writing|Writing Articles|Writing Letters|Blogging|Making Handicrafts|Making Jewelry|Flower Arranging|Interior Decoration

Learning Fashion Design|Exploring Fashion Trends|Fabric Crafting|Tailoring|Embroidery|Learning Textile Design|Learning Garment Design|Clothing Customization|Upcycling Clothes|Making Accessories

Exploring Business Ideas|Researching Products|Online Shopping|Listening to Audiobooks|Watching Motivational Videos|Learning Photography|Playing Musical Instruments|Exploring Architecture|Planning Future Projects|Exploring Career Opportunities
"""


class Command(BaseCommand):

    help = "Seed 200 central free time activities."

    @transaction.atomic
    def handle(self, *args, **options):

        names = [
            name.strip()
            for group in ACTIVITY_GROUPS.strip().splitlines()
            for name in group.split("|")
            if name.strip()
        ]

        normalized = {
            name.casefold()
            for name in names
        }

        if len(names) != 200:
            raise ValueError(
                f"Expected 200 activities, found {len(names)}."
            )

        if len(normalized) != 200:
            raise ValueError(
                "Duplicate activity names found."
            )

        created_count = 0
        existing_count = 0

        for name in names:
            slug = slugify(name)

            if not slug or len(slug) > 50:
                raise ValueError(
                    f"Invalid activity slug: {name}"
                )

            _, created = FreeTimeActivity.objects.get_or_create(
                name=name,
                defaults={
                    "slug": slug,
                },
            )

            if created:
                created_count += 1
            else:
                existing_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed activities: {len(names)}"
            )
        )

        self.stdout.write(
            f"New activities added: {created_count}"
        )

        self.stdout.write(
            f"Already existing: {existing_count}"
        )

        self.stdout.write(
            "Total library activities: "
            f"{FreeTimeActivity.objects.count()}"
        )
