"""One explicit vehicle-intake schema, installed lazily in the registration transaction."""

from typing import Literal

from xymphony_api.claims.contracts import Condition, FieldSpec, FormSchema, RequirementSpec


def motor_schema() -> FormSchema:
    review: tuple[Literal["operator_review"], ...] = ("operator_review",)
    # This fixture requires explicit staff review, never verified customer consent.
    return FormSchema(
        schema_key="motor_vehicle_intake",
        version=1,
        claim_type="motor_vehicle",
        fields=(
            FieldSpec(
                id="policyNumber",
                label="Policy number",
                type="string",
                customer_editable=False,
                max_length=80,
                confirmation_sources=review,
            ),
            FieldSpec(
                id="claimantName",
                label="Claimant name",
                type="string",
                max_length=200,
                confirmation_sources=review,
            ),
            FieldSpec(
                id="contactNumber",
                label="Contact phone (E.164)",
                type="string",
                format="phone_e164",
                max_length=16,
                confirmation_sources=review,
            ),
            FieldSpec(
                id="incidentDate", label="Incident date", type="date", confirmation_sources=review
            ),
            FieldSpec(
                id="incidentType",
                label="Incident type",
                type="enum",
                allowed_values=("Vehicle collision", "Vehicle theft", "Weather damage"),
                confirmation_sources=review,
            ),
            FieldSpec(
                id="incidentDescription",
                label="Incident description",
                type="string",
                min_length=10,
                confirmation_sources=review,
            ),
            FieldSpec(
                id="incidentLocation",
                label="Incident location",
                type="string",
                max_length=500,
                confirmation_sources=review,
            ),
            FieldSpec(
                id="estimatedDamageAmount",
                label="Estimated damage",
                type="money",
                currency="USD",
                confirmation_sources=review,
            ),
            FieldSpec(
                id="hasOtherParty",
                label="Was another party involved?",
                type="boolean",
                confirmation_required=False,
            ),
            FieldSpec(
                id="otherPartyDetails",
                label="Other party details",
                type="string",
                applicable_when=Condition(field_id="hasOtherParty", equals=True),
                allow_not_applicable=True,
                confirmation_sources=review,
            ),
        ),
        requirements=(
            RequirementSpec(
                id="identity", label="Policy and claimant", fields=("policyNumber", "claimantName")
            ),
            RequirementSpec(id="contact", label="Contact details", fields=("contactNumber",)),
            RequirementSpec(
                id="incident",
                label="Incident information",
                fields=("incidentDate", "incidentType", "incidentDescription", "incidentLocation"),
            ),
            RequirementSpec(
                id="damage", label="Damage estimate", fields=("estimatedDamageAmount",)
            ),
            RequirementSpec(
                id="other_party", label="Other party", fields=("hasOtherParty", "otherPartyDetails")
            ),
            RequirementSpec(id="photos", label="Damage photos", document_id="damagePhotos"),
            RequirementSpec(
                id="police_report",
                label="Police report",
                document_id="policeReport",
                applicable_when=Condition(field_id="incidentType", equals="Vehicle theft"),
            ),
        ),
    )
