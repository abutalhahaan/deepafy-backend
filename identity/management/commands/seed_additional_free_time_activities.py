from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from identity.models import FreeTimeActivity


ACTIVITIES = """
Reading Fantasy Books|Reading Mystery Books|Reading Science Fiction|Reading Travel Books|Reading Business Books|Reading Technology Books|Reading Self Help Books|Reading Short Stories|Reading Historical Fiction|Reading Graphic Novels
Reading Manga|Reading Online Forums|Reading Wikipedia|Reading Book Reviews|Joining Book Clubs|Discussing Books|Reading Research Papers|Reading Science News|Reading Financial News|Reading Fashion Magazines
Learning Mathematics|Learning Geography|Learning Astronomy|Learning Psychology|Learning Philosophy|Learning Economics|Learning Agriculture|Learning Architecture|Learning Graphic Design|Learning Video Editing

Watching Comedy Shows|Watching Talk Shows|Watching Game Shows|Watching Reality Shows|Watching Cartoons|Watching Live Concerts|Watching Stand Up Comedy|Watching Movie Trailers|Watching Short Films|Watching Web Series
Watching Educational Videos|Watching Cooking Shows|Watching Travel Shows|Watching Animal Videos|Watching Music Videos|Watching Dance Videos|Watching Historical Films|Watching Science Programs|Watching Technology Reviews|Watching Fashion Shows
Listening to Radio|Listening to Audiobooks|Listening to Classical Music|Listening to Folk Music|Listening to Instrumental Music|Listening to Rock Music|Listening to Pop Music|Listening to Jazz Music|Listening to News|Listening to Motivational Talks

Playing Baseball|Playing Rugby|Playing Hockey|Playing Handball|Playing Squash|Playing Bowling|Playing Billiards|Playing Darts|Playing Archery|Playing Kabaddi
Playing Ludo|Playing Snooker|Playing Frisbee|Playing Pickleball|Playing Table Football|Practicing Karate|Practicing Taekwondo|Practicing Boxing|Practicing Martial Arts|Practicing Gymnastics
Weight Training|Strength Training|Stretching|Skipping Rope|Aerobics|Pilates|Zumba|Trail Running|Nature Walks|Outdoor Exercise

Building Personal Websites|Designing Mobile Apps|Creating Digital Portfolios|Exploring Open Source Software|Contributing to Open Source|Learning Web Development|Learning Mobile App Development|Learning Database Management|Learning Cloud Computing|Learning Cybersecurity
Exploring New Mobile Apps|Exploring New Software|Exploring Operating Systems|Customizing Computers|Assembling Computers|Repairing Computers|Repairing Mobile Phones|Exploring Smart Home Technology|Exploring Virtual Reality|Exploring Augmented Reality
Exploring 3D Printing|Learning CAD Design|Learning Game Development|Creating Digital Games|Designing User Interfaces|Designing User Experiences|Exploring Blockchain Technology|Exploring Data Analytics|Learning Machine Learning|Learning Digital Marketing

Watercolor Painting|Oil Painting|Acrylic Painting|Portrait Drawing|Landscape Painting|Charcoal Drawing|Pencil Drawing|Comic Drawing|Character Design|Illustration
Making Paper Flowers|Making Greeting Cards|Making Scrapbooks|Making Candles|Making Soap|Making Pottery|Clay Modeling|Ceramic Painting|Making Wall Decorations|Making Home Crafts
Crocheting|Quilting|Cross Stitching|Making Bracelets|Making Necklaces|Making Gift Items|Decorating Notebooks|Creating Collages|Making Miniature Models|Making Recycled Art

Backpacking|Mountain Climbing|Rock Climbing|Bird Photography|Wildlife Photography|Landscape Photography|Sunrise Watching|Sunset Watching|Cloud Watching|Moon Watching
Exploring Waterfalls|Exploring Rivers|Exploring Lakes|Visiting Zoos|Visiting Aquariums|Visiting Botanical Gardens|Visiting National Parks|Visiting Art Galleries|Visiting Book Fairs|Visiting Cultural Festivals
Exploring Rural Areas|Exploring City Streets|Exploring Architecture in Cities|Long Distance Walking|Picnicking|Outdoor Photography|Beach Camping|Kayaking|Canoeing|Snorkeling

Playing with Family Members|Family Movie Nights|Family Game Nights|Family Cooking|Family Travelling|Visiting Grandparents|Visiting Friends|Calling Friends|Video Calling Family|Chatting with Friends
Organizing Family Events|Organizing Birthday Parties|Attending Weddings|Attending Birthday Parties|Attending Community Gatherings|Joining Social Clubs|Joining Hobby Clubs|Joining Sports Clubs|Joining Cultural Groups|Joining Online Communities
Participating in Charity Events|Fundraising|Helping Elderly People|Mentoring Young People|Teaching Children|Helping Family Members|Sharing Knowledge|Organizing Group Activities|Participating in Cultural Programs|Participating in Local Festivals

Exploring Traditional Foods|Trying Street Food|Trying International Cuisine|Making Traditional Desserts|Making Homemade Snacks|Making Smoothies|Making Fruit Juices|Making Ice Cream|Making Chocolate|Making Sandwiches
Making Pizza|Making Pasta|Making Salads|Making Pickles|Making Jams|Decorating Cakes|Cake Making|Bread Making|Exploring Healthy Foods|Preparing Healthy Meals
Learning Nutrition|Organizing the Kitchen|Setting the Dining Table|Hosting Dinner Parties|Making Homemade Drinks|Trying Herbal Tea|Exploring Coffee Culture|Exploring Tea Culture|Learning Food Presentation|Creating Personal Recipe Collections

Setting Personal Goals|Planning Weekly Activities|Planning Monthly Activities|Planning Travel|Planning Family Activities|Planning Personal Finances|Tracking Personal Expenses|Managing Personal Budget|Saving Money|Exploring Investment Knowledge
Improving Time Management|Improving Communication Skills|Practicing Public Speaking|Practicing Mindfulness|Practicing Gratitude|Practicing Positive Thinking|Writing Personal Reflections|Writing Personal Plans|Organizing Digital Files|Organizing Personal Documents
Creating To Do Lists|Creating Vision Boards|Building Healthy Habits|Breaking Bad Habits|Learning Leadership Skills|Learning Negotiation Skills|Learning Problem Solving|Learning Decision Making|Practicing Memory Exercises|Practicing Concentration

Learning Magic Tricks|Performing Magic Tricks|Collecting Books|Collecting Postcards|Collecting Keychains|Collecting Toys|Collecting Model Cars|Collecting Sports Cards|Collecting Movie Posters|Collecting Vinyl Records
Building Model Cars|Building Model Airplanes|Building Model Ships|Building Toy Houses|Building Mechanical Models|Making Kite Designs|Flying Kites|Making Paper Airplanes|Solving Rubiks Cube|Solving Logic Puzzles
Exploring Genealogy|Researching Family History|Learning about Cultures|Learning Traditional Crafts|Exploring Home Decoration Ideas|Designing Personal Spaces|Making Handmade Gifts|Exploring New Hobbies|Sharing Hobby Experiences|Organizing Hobby Collections
"""


class Command(BaseCommand):

    help = "Add 300 more central free time activities."

    @transaction.atomic
    def handle(self, *args, **options):

        names = [
            name.strip()
            for line in ACTIVITIES.strip().splitlines()
            for name in line.split("|")
            if name.strip()
        ]

        keys = [name.casefold() for name in names]
        slugs = [slugify(name) for name in names]

        if len(names) != 300:
            raise ValueError(
                f"Expected 300 activities, found {len(names)}."
            )

        if len(set(keys)) != 300:
            raise ValueError(
                "Duplicate activity names in seed data."
            )

        if len(set(slugs)) != 300:
            raise ValueError(
                "Duplicate slugs in seed data."
            )

        existing = {
            activity.name.casefold(): activity
            for activity in FreeTimeActivity.objects.all()
        }

        created_count = 0
        existing_count = 0

        for name, slug in zip(names, slugs):

            if len(name) > 200 or not slug or len(slug) > 50:
                raise ValueError(
                    f"Invalid activity name or slug: {name}"
                )

            if name.casefold() in existing:
                existing_count += 1
                continue

            if FreeTimeActivity.objects.filter(slug=slug).exists():
                raise ValueError(
                    f"Slug already belongs to another activity: {slug}"
                )

            FreeTimeActivity.objects.create(
                name=name,
                slug=slug,
            )

            created_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Additional seed activities: {len(names)}"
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
