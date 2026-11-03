from rest_framework import serializers

from .models import APIKey


class APIKeySerializer(serializers.ModelSerializer):
    prefix = serializers.CharField(source="display_prefix", read_only=True)
    mode = serializers.ChoiceField(choices=APIKey.Mode.choices, required=False)

    class Meta:
        model = APIKey
        fields = ["id", "name", "mode", "prefix", "is_active", "last_used_at", "created_at"]
        read_only_fields = ["id", "prefix", "is_active", "last_used_at", "created_at"]


class APIKeyCreatedSerializer(APIKeySerializer):
    key = serializers.CharField(read_only=True, help_text="The full API key. Shown only once; store it now.")

    class Meta(APIKeySerializer.Meta):
        fields = APIKeySerializer.Meta.fields + ["key"]
