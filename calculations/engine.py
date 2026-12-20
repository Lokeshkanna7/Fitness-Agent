from dataclasses import dataclass, asdict
from math import isfinite

ACTIVITY = {'Sedentary':1.2,'Light':1.375,'Moderate':1.55,'Very active':1.725,'Extra active':1.9}
GOALS = {'maintain':0,'recomposition':0,'gain':200,'lose':-250}

def bounded(name, value, low, high):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value) or not low <= value <= high:
        raise ValueError(f'{name} must be between {low} and {high}')
    return float(value)

def calculate_bmi(weight_kg,height_cm):
    return bounded('Weight',weight_kg,30,300)/(bounded('Height',height_cm,120,230)/100)**2

def calculate_bmr(age,weight_kg,height_cm,equation_sex):
    bounded('Age',age,18,100)
    if int(age)!=age or equation_sex not in ('male','female'): raise ValueError('Invalid age or equation coefficient')
    return 10*bounded('Weight',weight_kg,30,300)+6.25*bounded('Height',height_cm,120,230)-5*age+(5 if equation_sex=='male' else -161)

def calculate_tdee(bmr,activity_factor):
    return bounded('BMR',bmr,1,6000)*bounded('Activity factor',activity_factor,1.2,1.9)

def calorie_target(tdee,goal,bmi,bmr):
    if goal not in GOALS: raise ValueError('Unknown goal')
    if bmi<18.5 and goal in ('lose','recomposition'): raise ValueError('This goal is outside the self-guided prototype scope at BMI below 18.5.')
    target=round((tdee+GOALS[goal])/10)*10
    if target < max(1500,bmr) or target>5000: raise ValueError('Target outside conservative prototype limits; seek individualized guidance.')
    return target

def calculate_macros(calories,weight_kg):
    bounded('Calories',calories,1500,5000); bounded('Weight',weight_kg,30,300)
    protein=round(1.8*weight_kg,2); fat=round(max(.8*weight_kg,.25*calories/9),2)
    carbs=round((calories-4*protein-9*fat)/4,2)
    if carbs<0: raise ValueError('Macro allocation infeasible')
    return dict(protein_g=protein,fat_g=fat,carbs_g=carbs,fiber_g=round(14*calories/1000,2))

def estimate(age,weight_kg,height_cm,equation_sex,activity_factor,goal):
    bmi=calculate_bmi(weight_kg,height_cm); bmr=calculate_bmr(age,weight_kg,height_cm,equation_sex); tdee=calculate_tdee(bmr,activity_factor)
    calories=calorie_target(tdee,goal,bmi,bmr)
    return dict(bmi=bmi,bmr=bmr,tdee=tdee,calories=calories,**calculate_macros(calories,weight_kg))
