"""Strict API input contracts; all identifiers and amounts are validated again by services."""
from typing import Annotated,Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

class Input(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True,allow_inf_nan=False)

ID=Annotated[str,StringConstraints(min_length=1,max_length=100)]
Day=Annotated[str,StringConstraints(pattern=r'^\d{4}-\d{2}-\d{2}$')]
Name=Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=160)]
Prep=Literal['raw','cooked','as_sold','unknown']
Weight=Annotated[float,Field(ge=30,le=300)]
Grams=Annotated[float,Field(ge=.01,le=10000)]
Nutrient=Annotated[float,Field(ge=0,le=100000)]
Load=Annotated[float,Field(ge=0,le=2000)]
Reps=Annotated[int,Field(ge=1,le=1000)]

class Profile(Input):
    age: Annotated[int,Field(ge=18,le=100)]
    weight_kg: Weight
    height_cm: Annotated[float,Field(ge=120,le=230)]
    equation_sex: Literal['male','female']
    activity_factor: Annotated[float,Field(ge=1.2,le=1.9)]
    goal: Literal['maintain','gain','lose','recomposition']
    preferences: Annotated[str,Field(max_length=2000)]=''

class ProfileSave(Profile):
    confirmed: Literal[True]

class Food(Input):
    name: Name
    preparation: Prep
    basis_g: Grams
    calories: Nutrient
    protein_g: Nutrient|None=None
    carbs_g: Nutrient|None=None
    fat_g: Nutrient|None=None
    fiber_g: Nutrient|None=None

class Query(Input):
    query: Name

class CacheFood(Input):
    search_id: ID
    source_key: ID
    preparation: Prep
    confirmed: Literal[True]

class FoodItem(Input):
    food_id: ID
    grams: Grams

class Meal(Input):
    day: Day
    meal_type: Literal['breakfast','lunch','dinner','snack','other']
    items: Annotated[list[FoodItem],Field(min_length=1,max_length=30)]

class SetItem(Input):
    exercise_id: ID
    reps: Reps
    load_kg: Load|None

class Workout(Input):
    day: Day
    items: Annotated[list[SetItem],Field(min_length=1,max_length=100)]
    duration_min: Annotated[float,Field(ge=0,le=1440)]|None=None

class WeightInput(Input):
    day: Day
    kg: Weight
    notes: Annotated[str,Field(max_length=500)]=''

class Steps(Input):
    day: Day
    steps: Annotated[int,Field(ge=0,le=100000)]

class Repeat(Input):
    day: Day

class Quantity(Input):
    grams: Grams

class EditWeight(Input):
    kg: Weight

class EditSet(Input):
    reps: Reps
    load_kg: Load|None

class PlanItem(Input):
    exercise_id: ID
    sets: Annotated[int,Field(ge=1,le=20)]
    reps: Annotated[int,Field(ge=1,le=100)]

class Plan(Input):
    name: Name
    items: Annotated[list[PlanItem],Field(min_length=1,max_length=50)]

class Activity(Input):
    day: Day
    activity_type: Literal['walking','cricket','cycling','other']
    duration_min: Annotated[float,Field(gt=0,le=1440)]
    confirmed: Literal[True]

class Confirm(Input):
    kind: Literal['meal','workout','weight','steps']
    confirmed: Literal[True]

class Cancel(Input):
    kind: Literal['meal','workout','weight','steps','selection']

class Message(Input):
    text: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=4000)]
    model: Literal['qwen3:4b','qwen3:8b']='qwen3:4b'
    provider: Literal['ollama','openai','gemini','claude']='ollama'
    cloud_consent: bool=False

class Selection(Input):
    action_id: ID
    indices: Annotated[list[Annotated[int,Field(ge=0,le=14)]],Field(min_length=1,max_length=8)]
    confirmed: Literal[True]

class Login(Input):
    username: Annotated[str,StringConstraints(min_length=1,max_length=64)]
    password: Annotated[str,StringConstraints(min_length=1,max_length=256)]
